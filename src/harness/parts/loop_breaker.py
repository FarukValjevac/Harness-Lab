"""Stops an agent that repeats the same failing tool call."""

from typing import Any, NotRequired

from langchain.agents.middleware import AgentMiddleware, AgentState
from langchain_core.callbacks import dispatch_custom_event
from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.runtime import Runtime

from harness.parts.answer_gate import steps

REPEAT_LIMIT = 2

STUCK = (
    "You made the same failing call {n} times in a row. It will not work. Stop and change your approach: "
    "read the relevant file first, look at the error message, or use a different tool."
)


def _signatures(messages: list[Any]) -> dict[str, str]:
    """Map each tool call id to its `name:args` signature, for every AI message in the run."""
    signatures = {}
    for message in messages:
        for call in getattr(message, "tool_calls", None) or []:
            signatures[call["id"]] = f"{call.get('name')}:{sorted((call.get('args') or {}).items())!r}"
    return signatures


class LoopBreakerState(AgentState[Any]):
    """Agent state with the loop breaker's counters, checkpointed so they survive interrupts."""

    loop_repeats: NotRequired[int]
    loop_last_failure: NotRequired[str]
    loop_scanned: NotRequired[int]


class LoopBreaker(AgentMiddleware[LoopBreakerState, Any, Any]):
    """Stops repeats of the same failing tool call.

    Counts consecutive identical tool calls whose result is an error; from `repeat_limit` on, the
    model is told after each one to change its approach.
    """

    state_schema = LoopBreakerState

    def __init__(self, repeat_limit: int = REPEAT_LIMIT) -> None:
        super().__init__()
        self.repeat_limit = repeat_limit

    def before_agent(self, state: LoopBreakerState, runtime: Runtime[Any]) -> dict[str, Any] | None:
        return {"loop_repeats": 0, "loop_last_failure": "", "loop_scanned": len(state.get("messages", []))}

    def before_model(self, state: LoopBreakerState, runtime: Runtime[Any]) -> dict[str, Any] | None:
        messages = list(state.get("messages", []))
        scanned = state.get("loop_scanned", 0)
        scanned = 0 if scanned > len(messages) else scanned
        signatures = _signatures(messages)
        repeats = state.get("loop_repeats", 0)
        last_failure = state.get("loop_last_failure", "")
        results = [message for message in messages[scanned:] if isinstance(message, ToolMessage)]
        for message in results:
            failed = message.status == "error"
            signature = signatures.get(message.tool_call_id, "")
            repeats = repeats + 1 if failed and signature == last_failure else int(failed)
            last_failure = signature if failed else ""
        update: dict[str, Any] = {
            "loop_repeats": repeats,
            "loop_last_failure": last_failure,
            "loop_scanned": len(messages),
        }
        if results and repeats >= self.repeat_limit:
            dispatch_custom_event("stuck", {"step": steps(messages), "repeats": repeats})
            return {**update, "messages": [HumanMessage(content=STUCK.format(n=repeats))]}
        return update
