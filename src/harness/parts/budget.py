"""Caps what one run may use."""

import time
from collections.abc import Callable
from typing import Any, NotRequired

from langchain.agents.middleware import AgentMiddleware, hook_config
from langgraph.runtime import Runtime

from harness.parts.ending import NOT_ENDED, EndState, ending


class BudgetState(EndState):
    """What the run has used so far."""

    budget_calls: NotRequired[int]
    budget_started: NotRequired[float]


class Budget(AgentMiddleware[BudgetState, Any, Any]):
    """Ends the run cleanly, before the next model call, once a cap is reached.

    The state then says why: `status` is "max_steps" or "timeout", and `reason` names the cap.
    """

    state_schema = BudgetState

    def __init__(
        self,
        max_calls: int | None = None,
        *,
        max_seconds: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__()
        self.max_calls = max_calls
        self.max_seconds = max_seconds
        self.clock = clock

    def before_agent(self, state: BudgetState, runtime: Runtime[Any]) -> dict[str, Any] | None:
        return {**NOT_ENDED, "budget_calls": 0, "budget_started": self.clock()}

    @hook_config(can_jump_to=["end"])
    def before_model(self, state: BudgetState, runtime: Runtime[Any]) -> dict[str, Any] | None:
        calls = state.get("budget_calls", 0)
        if self.max_calls is not None and calls >= self.max_calls:
            return ending("max_steps", f"step limit of {self.max_calls} reached")
        if self.max_seconds is not None and self.clock() - state["budget_started"] > self.max_seconds:
            return ending("timeout", f"time limit of {self.max_seconds:.0f}s reached")
        return {"budget_calls": calls + 1}
