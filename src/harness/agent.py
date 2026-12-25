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
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, StructuredTool
from langgraph.config import get_config
from langgraph.prebuilt.tool_node import INVALID_TOOL_NAME_ERROR_TEMPLATE
from langgraph.runtime import Runtime

from harness.checks import standard_checks
from harness.config import Config, Part
from harness.cost import Spending
from harness.models import RateLimited, Unavailable
from harness.parts import (
    Budget,
    CheckGate,
    CitationGuard,
    ContextReset,
    Guides,
    LoopBreaker,
    Reviewer,
    Screener,
    ToolErrors,
    ToolRepair,
    TrimHistory,
)
from harness.parts.answer_gate import steps
from harness.parts.check_gate import EDIT_TOOLS
from harness.parts.context_reset import prompt_tokens
from harness.parts.ending import ending
from harness.parts.tool_repair import call_with_id
from harness.repo import workspace_diff
from harness.task import RESEARCH_FORMAT, TaskSpec, task_prompt
from harness.tools.files import Workspace, file_tools
from harness.tools.shell import Runner, command_tool, make_runner
from harness.tools.web import PageCache, web_tools

Status = Literal[
    "done", "max_steps", "timeout", "max_dollars", "model_error", "rate_limited", "unavailable", "reset", "crash"
]

CRASH: Status = "crash"
"""A session that raised. Only a job has this status: it catches the error and goes on."""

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


AnyPart = AgentMiddleware[Any, Any, Any]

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

    def __init__(self, tools: Sequence[BaseTool], middleware: Sequence[AnyPart]) -> None:
        super().__init__()
        self.tools = tools  # the agent offers the model these first, then those of the parts
        self.available = [*tools, *(tool for part in middleware for tool in getattr(part, "tools", []))]
        self.run: Callable[[ToolCallRequest], Any] = call_tool
        for part in reversed(middleware):
            if type(part).wrap_tool_call is not AgentMiddleware.wrap_tool_call:
                self.run = partial(part.wrap_tool_call, handler=self.run)

    def wrap_model_call(
        self, request: ModelRequest[Any], handler: Callable[[ModelRequest[Any]], ModelResponse[Any]]
    ) -> ModelResponse[Any]:
        """Gives a call without an id one: a tool's result names the call it answers."""
        response = handler(request)
        for reply in response.result:
            if isinstance(reply, AIMessage):
                reply.tool_calls = [call_with_id(c["name"], c["args"], c["id"]) for c in reply.tool_calls]
        return response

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
    if request.tool is None:  # `ToolRepair` answers these before they get here; without it, LangGraph's own words
        name, available = request.tool_call["name"], ", ".join(tool.name for tool in request.runtime.tools)
        error = INVALID_TOOL_NAME_ERROR_TEMPLATE.format(requested_tool=name, available_tools=available)
        return ToolMessage(error, tool_call_id=request.tool_call["id"], name=name, status="error")
    return request.tool.invoke(request.tool_call)


def _ignore(event: str, data: dict[str, Any]) -> None:
    pass


def run_agent(
    task: str,
    *,
    model: BaseChatModel,
    tools: Sequence[BaseTool],
    system: str,
    parts: Sequence[AnyPart] = (),
    emit: Emit = _ignore,
    spending: Spending | None = None,
) -> RunResult:
    """Run the agent until it gives a final answer that every one of the `parts` accepts, or until one ends the run.

    The `parts` run in the order given: `before_model` in this order and `after_model` in reverse; around a model or
    tool call, the first one is the outermost. `spending` records the agent's own calls.
    """
    start = TraceStart(emit, task)
    middleware: list[AnyPart] = [
        Trace(emit, spending or Spending()),
        *parts,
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
    except Unavailable as exc:
        state |= ending("unavailable", str(exc))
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
    screener: BaseChatModel | None = None,
    runner: Runner | None = None,
    web_client: httpx.Client | None = None,
    extra_context: str = "",
    emit: Emit = _ignore,
    spending: Spending | None = None,
) -> RunResult:
    """Work on one task in the workspace, with the parts that the config lists.

    `spending` counts every model call toward the dollar limit: the worker's, the reviewer's, the screener's
    and that for a handoff note. Sessions that share a limit share it.
    """
    h = config.harness
    spending = spending or Spending(config.prices)
    budget = Budget(
        h.max_steps,
        max_seconds=h.max_minutes * 60,
        max_dollars=h.max_dollars,
        spent=lambda: spending.dollars,
    )
    review_model, screen_model = reviewer or model, screener or model
    tools: list[StructuredTool]
    guides: Callable[[], Guides]
    gate: dict[Part, Callable[[], AnyPart]]
    told = config.instructions
    if spec.kind == "research":
        system, rubric = told.worker_research, told.reviewer_research
        cache = PageCache()
        tools = web_tools(cache, web_client)
        guides = partial(Guides, text=RESEARCH_FORMAT)  # AGENTS.md is about code
        gate = {"CitationGuard": lambda: CitationGuard(cache.texts)}
    else:
        system, rubric = told.worker_code, told.reviewer_code
        runner = runner or make_runner(config.sandbox)
        tools = [*file_tools(ws), command_tool(ws, runner, config.sandbox)]
        guides = partial(Guides, ws.root, may_read=ws.contains)
        checks = standard_checks(h.checks, ws, runner)
        gate = {"CheckGate": lambda: CheckGate(checks, edit_tools=EDIT_TOOLS if h.check_after_edit else ())}
    # The order is fixed here because some orders are wrong.
    available: dict[Part, Callable[[], AnyPart]] = {
        "LoopBreaker": LoopBreaker,
        "TrimHistory": TrimHistory,
        # around every part that adds to a tool's result, so it reads what the worker will
        "Screener": lambda: Screener(
            screen_model,
            trusted=guides().doc_texts() if "Guides" in h.parts else (),
            call_record=partial(spending.record, screen_model),
        ),
        "ToolErrors": ToolErrors,  # around the parts that may raise in a tool call
        "Guides": guides,  # before the reset, which asks for the note with the whole system prompt
        # before the limits: a fresh session gets its own steps and time, but no new dollars
        "ContextReset": lambda: ContextReset(
            model,
            int(h.context_tokens * h.reset_at),
            call_record=partial(spending.record, model),
            may_reset=lambda: budget.out_of_dollars() is None,
        ),
        "Budget": lambda: budget,
        # the last gate judges an answer first: the cheap, deterministic checks before the reviewer
        "Reviewer": lambda: Reviewer(
            review_model,
            task_prompt(spec),
            kind=spec.kind,
            rubric=rubric,
            work=lambda answer: answer if spec.kind == "research" else workspace_diff(ws),
            rounds=h.review_rounds,
            call_record=partial(spending.record, review_model),
        ),
        **gate,
        "ToolRepair": ToolRepair,  # last, so every other part sees the repaired reply
    }
    parts = [make() for name, make in available.items() if name in h.parts]

    task = task_prompt(spec) + (f"\n\n{extra_context}" if extra_context else "")
    return run_agent(
        task,
        model=model,
        tools=tools,
        system=system,
        parts=parts,
        emit=emit,
        spending=spending,
    )
