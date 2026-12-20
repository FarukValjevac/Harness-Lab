"""Harness parts as LangChain middleware, reusable in any `create_agent`.

Nothing in this module imports from the rest of harness-lab, so another project can depend on
`harness.parts` alone. Each part is a middleware in the list, so the evals can measure it by
dropping it. See `examples/drop_in.py` for the smallest possible use.
"""

from collections.abc import Callable
from typing import Any, NotRequired

from langchain.agents.middleware import AgentMiddleware, AgentState, hook_config
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.errors import GraphBubbleUp
from langgraph.runtime import Runtime

REPEAT_LIMIT = 2

STUCK = (
    "You made the same failing call {n} times in a row. It will not work. Stop and change your approach: "
    "read the relevant file first, look at the error message, or use a different tool."
)

OUT_OF_BUDGET = "The budget of {calls} model calls is used up. Stop here."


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

    Counts consecutive identical tool calls whose result is an error; once the count reaches
    `repeat_limit` the model is told to change its approach, and the counter resets.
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
        stuck: dict[str, Any] = {}
        for message in messages[scanned:]:
            if not isinstance(message, ToolMessage):
                continue
            failed = message.status == "error"
            signature = signatures.get(message.tool_call_id, "")
            repeats = repeats + 1 if failed and signature == last_failure else int(failed)
            last_failure = signature if failed else ""
            if repeats >= self.repeat_limit and not stuck:
                stuck = {"messages": [HumanMessage(content=STUCK.format(n=repeats))]}
                repeats = 0
        return {**stuck, "loop_repeats": repeats, "loop_last_failure": last_failure, "loop_scanned": len(messages)}


class BudgetState(AgentState[Any]):
    """Agent state with the number of model calls made in this run."""

    budget_calls: NotRequired[int]


class Budget(AgentMiddleware[BudgetState, Any, Any]):
    """Caps the model calls in one run; when they run out the run ends cleanly."""

    state_schema = BudgetState

    def __init__(self, max_calls: int = 20) -> None:
        super().__init__()
        self.max_calls = max_calls

    def before_agent(self, state: BudgetState, runtime: Runtime[Any]) -> dict[str, Any] | None:
        return {"budget_calls": 0}

    @hook_config(can_jump_to=["end"])
    def before_model(self, state: BudgetState, runtime: Runtime[Any]) -> dict[str, Any] | None:
        if state.get("budget_calls", 0) >= self.max_calls:
            return {"jump_to": "end", "messages": [AIMessage(content=OUT_OF_BUDGET.format(calls=self.max_calls))]}
        return None

    def after_model(self, state: BudgetState, runtime: Runtime[Any]) -> dict[str, Any] | None:
        return {"budget_calls": state.get("budget_calls", 0) + 1}


class ToolErrors(AgentMiddleware[AgentState[Any], Any, Any]):
    """Returns a tool's error to the model as the tool's result instead of crashing the run."""

    def wrap_tool_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        try:
            return handler(request)
        except GraphBubbleUp:
            raise
        except Exception as exc:
            return self._error_message(request, exc)

    async def awrap_tool_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        try:
            return await handler(request)
        except GraphBubbleUp:
            raise
        except Exception as exc:
            return self._error_message(request, exc)

    def _error_message(self, request: Any, exc: Exception) -> ToolMessage:
        return ToolMessage(
            content=f"{request.tool_call['name']} failed with {type(exc).__name__}: {exc}",
            tool_call_id=request.tool_call["id"],
            name=request.tool_call["name"],
            status="error",
        )
