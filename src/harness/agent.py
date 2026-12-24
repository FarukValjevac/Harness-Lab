"""The agent loop: LangChain's `create_agent`, with one middleware per behaviour of the harness.

Everything that makes the agent *reliable* plugs in here: through a middleware, through `gate`
(may the agent finish?) and through `emit` (what happened?).
"""

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import Any, Literal, NotRequired

from langchain.agents import AgentState, create_agent
from langchain.agents.middleware import (
    AgentMiddleware,
    ModelRequest,
    ModelResponse,
    ToolErrorMiddleware,
    hook_config,
)
from langchain.agents.middleware.types import ToolCallRequest
from langchain.tools import ToolRuntime
from langchain_core.exceptions import ModelError
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage
from langchain_core.tools import BaseTool
from langgraph.config import get_config
from langgraph.runtime import Runtime

from harness.config import Price
from harness.cost import call_record
from harness.models import RateLimited
from harness.parts import LoopBreaker, LoopBreakerState
from harness.repair import ToolRepair

Status = Literal["done", "max_steps", "timeout", "model_error", "rate_limited", "reset"]

Emit = Callable[[str, dict[str, Any]], None]
Gate = Callable[[str], str | None]
"""Called with the agent's final answer. Return None to accept it, or feedback to send it back to work."""

NUDGE = "You replied with nothing. Call a tool, or give your final answer as plain text."
HANDOFF = (
    "Your context is almost full, so this session ends now and a fresh one continues your work. "
    "Write a short handoff note for it: what is done, what is left, and anything you learned "
    "(file names, errors, decisions). Reply with the note only, no tool calls."
)
SAME_ANSWER = (
    "You gave the same answer again, so it will be rejected again for the same reason. "
    "Do something different first: use a tool to get what is missing, then answer."
)


@dataclass(frozen=True)
class Limits:
    max_steps: int = 40
    max_seconds: float = 900.0
    reset_at_tokens: int | None = None
    """End the session with a handoff note once a prompt reaches this many tokens."""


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


class RunState(AgentState[Any]):
    """The conversation, plus why the run ended and what the gate last said."""

    status: NotRequired[Status]
    reason: NotRequired[str]
    answer: NotRequired[str]
    last_feedback: NotRequired[str]
    rejected_answer: NotRequired[str]


Hook = dict[str, Any] | None
"""What a middleware hook changes in the state."""


def ending(status: Status, reason: str, answer: str = "") -> dict[str, Any]:
    return {"jump_to": "end", "status": status, "reason": reason, "answer": answer}


def steps(messages: Sequence[Any]) -> int:
    """Model calls so far: each one adds one message."""
    return sum(isinstance(m, AIMessage) for m in messages)


def prompt_tokens(message: AIMessage) -> int:
    return message.usage_metadata["input_tokens"] if message.usage_metadata else 0


MAX_HISTORY_CHARS = 1_500
"""Long prose from the model (often repetition) is cut in the history so the context stays useful."""


def trimmed(message: AnyMessage) -> AnyMessage:
    text = message.text
    if not isinstance(message, AIMessage) or len(text) <= MAX_HISTORY_CHARS:
        return message
    cut = len(text) - MAX_HISTORY_CHARS
    return message.model_copy(update={"content": f"{text[:MAX_HISTORY_CHARS]}\n… [{cut} characters of your reply cut]"})


class Trace(AgentMiddleware[Any, Any, Any]):
    """Reports every model reply and tool result."""

    def __init__(self, emit: Emit, prices: Mapping[str, Price]) -> None:
        super().__init__()
        self.emit = emit
        self.prices = prices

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
                "call": call_record(request.model, reply, self.prices),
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


class TracedLoopBreaker(LoopBreaker):
    """Reports every time the loop breaker steps in."""

    def __init__(self, emit: Emit) -> None:
        super().__init__()
        self.emit = emit

    def before_model(self, state: LoopBreakerState, runtime: Runtime[Any]) -> Hook:
        update = super().before_model(state, runtime)
        if update and "messages" in update:
            self.emit("stuck", {"step": steps(state["messages"]), "repeats": update["loop_repeats"]})
        return update


class ContextReset(AgentMiddleware[RunState, Any, Any]):
    """Ends the session with a handoff note before the context window overflows and the model loses the start."""

    state_schema = RunState

    def __init__(
        self, model: BaseChatModel, system: str, reset_at_tokens: int, emit: Emit, prices: Mapping[str, Price]
    ) -> None:
        super().__init__()
        self.model = model
        self.system = system
        self.reset_at_tokens = reset_at_tokens
        self.emit = emit
        self.prices = prices

    @hook_config(can_jump_to=["end"])
    def before_model(self, state: RunState, runtime: Runtime[Any]) -> Hook:
        messages = state["messages"]
        tokens = next((prompt_tokens(m) for m in reversed(messages) if isinstance(m, AIMessage)), 0)
        if tokens < self.reset_at_tokens:
            return None
        history = [SystemMessage(self.system), *map(trimmed, messages), HumanMessage(HANDOFF)]
        call = None
        try:
            reply = self.model.invoke(history)
            note, call = reply.text.strip(), call_record(self.model, reply, self.prices)
        except ModelError as exc:
            note = f"(no handoff note: {exc})"
        self.emit("reset", {"step": steps(messages), "prompt_tokens": tokens, "note": note, "call": call})
        return ending("reset", f"context reached {tokens} tokens", note)


class RunLimits(AgentMiddleware[RunState, Any, Any]):
    """Ends the run when its steps or its time are used up."""

    state_schema = RunState

    def __init__(self, limits: Limits, clock: Callable[[], float]) -> None:
        super().__init__()
        self.limits = limits
        self.clock = clock
        self.started = clock()

    @hook_config(can_jump_to=["end"])
    def before_model(self, state: RunState, runtime: Runtime[Any]) -> Hook:
        if steps(state["messages"]) >= self.limits.max_steps:
            return ending("max_steps", f"step limit of {self.limits.max_steps} reached")
        if self.clock() - self.started > self.limits.max_seconds:
            return ending("timeout", f"time limit of {self.limits.max_seconds:.0f}s reached")
        return None


class FinishGate(AgentMiddleware[RunState, Any, Any]):
    """Lets the agent finish only with an answer the gate accepts; otherwise sends it back to work."""

    state_schema = RunState

    def __init__(self, gate: Gate | None, emit: Emit) -> None:
        super().__init__()
        self.gate = gate
        self.emit = emit

    @hook_config(can_jump_to=["model", "end"])
    def after_model(self, state: RunState, runtime: Runtime[Any]) -> Hook:
        reply = state["messages"][-1]
        assert isinstance(reply, AIMessage)
        if reply.tool_calls:
            return None
        answer = str(reply.text)
        if not answer.strip():
            return {"jump_to": "model", "messages": [HumanMessage(NUDGE)]}
        feedback = self.gate(answer) if self.gate else None
        if feedback is None:
            return ending("done", "final answer accepted", answer)
        step = steps(state["messages"])
        self.emit("gate", {"step": step, "feedback": feedback})
        if answer.strip() == state.get("rejected_answer"):  # same answer, same rejection: break the loop
            self.emit("stuck", {"step": step, "repeats": 2})
            feedback = f"{feedback}\n\n{SAME_ANSWER}"
        return {
            "jump_to": "model",
            "messages": [HumanMessage(feedback)],
            "last_feedback": feedback,
            "rejected_answer": answer.strip(),
        }


class TrimHistory(AgentMiddleware[Any, Any, Any]):
    """Shows the model its own long replies cut short."""

    def wrap_model_call(
        self, request: ModelRequest[Any], handler: Callable[[ModelRequest[Any]], ModelResponse[Any]]
    ) -> ModelResponse[Any]:
        return handler(request.override(messages=[trimmed(m) for m in request.messages]))


class ToolsInOrder(AgentMiddleware[Any, Any, Any]):
    """Runs the calls of a reply one by one, in the order the model asked: later ones may build on earlier ones.

    LangGraph's own tool node uses worker threads, which Ctrl-C does not stop. Here the tools run in the calling
    thread, inside the `wrap_tool_call` of every middleware as usual; the tool node finds each call answered.
    """

    def __init__(self, tools: Sequence[BaseTool], middleware: Sequence[AgentMiddleware[Any, Any, Any]]) -> None:
        super().__init__()
        self.available = list(tools)  # as `tools` the agent would register them a second time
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


def tool_failure(exc: Exception, request: ToolCallRequest) -> str:
    """A bug in a tool must not end the run."""
    return f"error: {request.tool_call['name']} failed unexpectedly: {type(exc).__name__}: {exc}"


def _ignore(event: str, data: dict[str, Any]) -> None:
    pass


def run_agent(
    task: str,
    *,
    model: BaseChatModel,
    tools: Sequence[BaseTool],
    system: str,
    limits: Limits = Limits(),
    gate: Gate | None = None,
    emit: Emit = _ignore,
    prices: Mapping[str, Price] = {},
    clock: Callable[[], float] = time.monotonic,
) -> RunResult:
    # `before_model` runs in this order; around a model or tool call, the first one is the outermost
    middleware: list[AgentMiddleware[Any, Any, Any]] = [Trace(emit, prices), TracedLoopBreaker(emit)]
    if limits.reset_at_tokens:
        middleware.append(ContextReset(model, system, limits.reset_at_tokens, emit, prices))
    middleware += [
        RunLimits(limits, clock),
        FinishGate(gate, emit),
        TrimHistory(),
        ToolErrorMiddleware(tool_failure),
        ToolRepair(),
    ]
    middleware.insert(0, ToolsInOrder(tools, middleware))  # `after_model` runs in reverse: after the finish gate
    agent = create_agent(model, tools, system_prompt=system, middleware=middleware)
    emit("start", {"system": system, "task": task, "model": model.name})
    state: dict[str, Any] = {}
    try:
        for update in agent.stream({"messages": [HumanMessage(task)]}, stream_mode="values"):
            state = update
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
    emit("stop", {"status": result.status, "reason": result.reason, "steps": result.steps})
    return result
