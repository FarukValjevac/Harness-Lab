"""Caps what one run may use."""

from typing import Any, NotRequired

from langchain.agents.middleware import AgentMiddleware, AgentState, hook_config
from langchain_core.messages import AIMessage
from langgraph.runtime import Runtime

OUT_OF_BUDGET = "The budget of {calls} model calls is used up. Stop here."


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
