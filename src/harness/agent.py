"""One agent session: LangChain's `create_agent` with the configured harness parts as its middleware.

Everything that makes the agent *reliable* plugs in here: through the middleware in `parts` and through `emit`
(what happened?).
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import Any, Literal

import httpx
from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse, hook_config
from langchain.agents.middleware.types import ToolCallRequest
from langchain.tools import ToolRuntime
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.exceptions import ModelError
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, StructuredTool
from langgraph.config import get_config
from langgraph.runtime import Runtime

from harness.checks import standard_checks
from harness.config import Config
from harness.cost import Spending
from harness.models import RateLimited
from harness.parts import (
    Budget,
    CheckGate,
    CitationGuard,
    ContextReset,
    Guides,
    LoopBreaker,
    Reviewer,
    ToolErrors,
    ToolRepair,
    TrimHistory,
)
from harness.parts.answer_gate import steps
from harness.parts.check_gate import EDIT_TOOLS
from harness.parts.context_reset import prompt_tokens
from harness.parts.ending import ending
from harness.repo import workspace_diff
from harness.task import RESEARCH_FORMAT, ROLES, TaskSpec, task_prompt
from harness.tools.files import Workspace, file_tools
from harness.tools.shell import Runner, command_tool, make_runner
from harness.tools.web import PageCache, web_tools

Status = Literal["done", "max_steps", "timeout", "max_dollars", "model_error", "rate_limited", "reset"]

Emit = Callable[[str, dict[str, Any]], None]

NUDGE = "You replied with nothing. Call a tool, or give your final answer as plain text."


@dataclass
class RunResult:
    status: Status
    answer: str = ""
    steps: int = 0
    reason: str = ""
    messages: list[AnyMessage] = field(default_factory=list)
    last_feedback: str = ""
    """The last reason the work was sent back, so a handoff can carry the real state."""

    @property
    def ok(self) -> bool:
        return self.status == "done"


Hook = dict[str, Any] | None
"""What a middleware hook changes in the state."""


class Trace(AgentMiddleware[Any, Any, Any]):
    """Reports every model reply and tool result."""

    def __init__(self, emit: Emit, spending: Spending) -> None:
        super().__init__()
        self.emit = emit
        self.spending = spending

    def wrap_model_call(
        self, request: ModelRequest[Any], handler: Callable[[ModelRequest[Any]], ModelResponse[Any]]
    ) -> ModelResponse[Any]:
        response = handler(request)
        reply = response.result[0]
        assert isinstance(reply, AIMessage)
        self.emit(
            "model",
            {
                "step": steps(request.state["messages"]) + 1,
                "content": str(reply.text),
                "tool_calls": len(reply.tool_calls),
                "prompt_tokens": prompt_tokens(reply),
                "completion_tokens": reply.usage_metadata["output_tokens"] if reply.usage_metadata else 0,
                "call": self.spending.record(request.model, reply),
            },
        )
        return response

    def wrap_tool_call(self, request: ToolCallRequest, handler: Callable[[ToolCallRequest], Any]) -> Any:
        result = handler(request)
        self.emit(
            "tool",
            {
                "step": steps(request.state["messages"]),
                "name": request.tool_call["name"],
                "arguments": request.tool_call["args"],
                "ok": result.status != "error",
                "output": result.content,
            },
        )
        return result


class TraceStart(AgentMiddleware[Any, Any, Any]):
    """Reports the start of the run, once, with the system prompt as the model reads it. Belongs last in the list."""

    def __init__(self, emit: Emit, task: str) -> None:
        super().__init__()
        self.emit = emit
        self.task = task
        self.started = False

    def report(self, system: str | None, model: BaseChatModel) -> None:
        if not self.started:
            self.started = True
            self.emit("start", {"system": system, "task": self.task, "model": model.name})

    def wrap_model_call(
        self, request: ModelRequest[Any], handler: Callable[[ModelRequest[Any]], ModelResponse[Any]]
    ) -> ModelResponse[Any]:
        self.report(request.system_prompt, request.model)
        return handler(request)


class PartEvents(BaseCallbackHandler):
    """Passes on what the parts report.

    They use LangChain's custom events and not LangGraph's `custom` stream: with that one LangGraph runs every
    step in a worker thread, which Ctrl-C does not stop.
    """

    raise_error = True

    def __init__(self, emit: Emit) -> None:
        self.emit = emit

    def on_custom_event(self, name: str, data: Any, **kwargs: Any) -> None:
        self.emit(name, data)


class EmptyReply(AgentMiddleware[Any, Any, Any]):
    """Asks again when the model says nothing."""

    @hook_config(can_jump_to=["model"])
    def after_model(self, state: Any, runtime: Runtime[Any]) -> Hook:
        reply = state["messages"][-1]
        if reply.tool_calls or reply.text.strip():
            return None
        return {"jump_to": "model", "messages": [HumanMessage(NUDGE)]}


class ToolsInOrder(AgentMiddleware[Any, Any, Any]):
    """Runs the calls of a reply one by one, in the order the model asked: later ones may build on earlier ones.

    LangGraph's own tool node uses worker threads, which Ctrl-C does not stop. Here the tools run in the calling
    thread, inside the `wrap_tool_call` of every middleware as usual; the tool node finds each call answered.
    """

    def __init__(self, tools: Sequence[BaseTool], middleware: Sequence[AgentMiddleware[Any, Any, Any]]) -> None:
        super().__init__()
        self.tools = tools  # the agent offers the model these first, then those of the parts
        self.available = [*tools, *(tool for part in middleware for tool in getattr(part, "tools", []))]
        self.run: Callable[[ToolCallRequest], Any] = call_tool
        for part in reversed(middleware):
            if type(part).wrap_tool_call is not AgentMiddleware.wrap_tool_call:
                self.run = partial(part.wrap_tool_call, handler=self.run)

    def after_model(self, state: Any, runtime: Runtime[Any]) -> Hook:
        by_name = {tool.name: tool for tool in self.available}
        results = []
        for call in state["messages"][-1].tool_calls:
            context = ToolRuntime(
                state, runtime.context, get_config(), runtime.stream_writer, call["id"], runtime.store, self.available
            )
            results.append(self.run(ToolCallRequest(call, by_name.get(call["name"]), state, context)))
        return {"messages": results}


def call_tool(request: ToolCallRequest) -> Any:
    assert request.tool is not None  # `ToolRepair` answers unknown tools
    return request.tool.invoke(request.tool_call)


def _ignore(event: str, data: dict[str, Any]) -> None:
    pass


def run_agent(
    task: str,
    *,
    model: BaseChatModel,
    tools: Sequence[BaseTool],
    system: str,
    parts: Sequence[AgentMiddleware[Any, Any, Any]] = (),
    emit: Emit = _ignore,
    spending: Spending | None = None,
) -> RunResult:
    """Run the agent until it gives a final answer that every one of the `parts` accepts, or until one ends the run.

    `spending` records the agent's own calls.
    """
    start = TraceStart(emit, task)
    # `before_model` runs in this order and `after_model` in reverse; around a model or tool call, the first one is
    # the outermost
    middleware: list[AgentMiddleware[Any, Any, Any]] = [
        Trace(emit, spending or Spending()),
        LoopBreaker(),
        TrimHistory(),
        ToolErrors(),
        *parts,
        ToolRepair(),
        EmptyReply(),
        start,
    ]
    middleware.insert(0, ToolsInOrder(tools, middleware))  # the tools run once every part has seen the reply
    agent = create_agent(model, system_prompt=system, middleware=middleware)
    state: dict[str, Any] = {}
    try:
        config: RunnableConfig = {"callbacks": [PartEvents(emit)]}
        for update in agent.stream({"messages": [HumanMessage(task)]}, config, stream_mode="values"):
            state = update
        if not state.get("status"):  # no part ended the run, so the last message is an answer that was accepted
            state |= ending("done", "final answer accepted", str(state["messages"][-1].text))
    except RateLimited as exc:
        state |= ending("rate_limited", str(exc))
    except ModelError as exc:
        state |= ending("model_error", str(exc))
    result = RunResult(
        state["status"],
        state["answer"],
        steps(state["messages"]),
        state["reason"],
        state["messages"],
        state.get("last_feedback", ""),
    )
    start.report(system, model)  # a part may end the run before the first call
    emit("stop", {"status": result.status, "reason": result.reason, "steps": result.steps})
    return result


def run_session(
    spec: TaskSpec,
    ws: Workspace,
    config: Config,
    model: BaseChatModel,
    *,
    reviewer: BaseChatModel | None = None,
    runner: Runner | None = None,
    web_client: httpx.Client | None = None,
    extra_context: str = "",
    emit: Emit = _ignore,
    spending: Spending | None = None,
) -> RunResult:
    """Work on one task in the workspace, with the parts that the config switches on.

    `spending` counts every model call toward the dollar limit: the worker's, the reviewer's and that for a handoff
    note. Sessions that share a limit share it.
    """
    h = config.harness
    spending = spending or Spending(config.prices)
    tools: list[StructuredTool]
    parts: list[AgentMiddleware[Any, Any, Any]] = []
    if h.guides:
        research = spec.kind == "research"  # AGENTS.md is about code; the research guide is the answer format
        parts.append(Guides(text=RESEARCH_FORMAT) if research else Guides(ws.root, may_read=ws.contains))
    budget = Budget(
        h.max_steps,
        max_seconds=h.max_minutes * 60,
        max_dollars=h.max_dollars,
        spent=lambda: spending.dollars,
    )
    if h.context_reset:  # before the limits: a fresh session gets its own steps and time, but no new dollars
        parts.append(
            ContextReset(
                model,
                int(h.context_tokens * h.reset_at),
                call_record=partial(spending.record, model),
                may_reset=lambda: budget.out_of_dollars() is None,
            )
        )
    parts.append(budget)
    if h.reviewer:
        review_model = reviewer or model
        parts.append(
            Reviewer(
                review_model,
                task_prompt(spec),
                kind=spec.kind,
                work=lambda answer: answer if spec.kind == "research" else workspace_diff(ws),
                rounds=h.review_rounds,
                call_record=partial(spending.record, review_model),
            )
        )
    # the last part judges an answer first: the cheap, deterministic checks before the reviewer
    if spec.kind == "research":
        cache = PageCache()
        tools = web_tools(cache, web_client)
        if "citations" in h.checks:
            parts.append(CitationGuard(cache.texts))
    else:
        runner = runner or make_runner(config.sandbox)
        tools = [*file_tools(ws), command_tool(ws, runner, config.sandbox)]
        if checks := standard_checks([c for c in h.checks if c != "citations"], ws, runner):
            parts.append(CheckGate(checks, edit_tools=EDIT_TOOLS if h.check_after_edit else ()))

    task = task_prompt(spec) + (f"\n\n{extra_context}" if extra_context else "")
    return run_agent(
        task,
        model=model,
        tools=tools,
        system=ROLES[spec.kind],
        parts=parts,
        emit=emit,
        spending=spending,
    )
