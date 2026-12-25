"""Caps what one run may use."""

import time
from collections.abc import Callable
from typing import Any, NotRequired

from langchain.agents.middleware import AgentMiddleware, hook_config
from langgraph.runtime import Runtime

from harness.parts.ending import NOT_ENDED, EndState, ending

UNKNOWN_COST = "a call has an unknown cost"
"""The end of the reason when the dollar cap cannot be kept, rather than reached."""


class BudgetState(EndState):
    """What the run has used so far."""

    budget_calls: NotRequired[int]
    budget_started: NotRequired[float]


class Budget(AgentMiddleware[BudgetState, Any, Any]):
    """Ends the run cleanly, before the next model call, once a cap is reached.

    The state then says why: `status` is "max_steps", "timeout" or "max_dollars", and `reason` names the cap.

    Calls and time count per run, and only the agent's own calls. `spent()` returns the dollars used so far, so it
    decides what the dollar cap covers: a reviewer's calls and earlier runs too, if it counts them. It returns None
    when it cannot tell because the cost of a call is unknown. That ends the run as well: such a cap cannot be kept.
    """

    state_schema = BudgetState

    def __init__(
        self,
        max_calls: int | None = None,
        *,
        max_seconds: float | None = None,
        max_dollars: float | None = None,
        spent: Callable[[], float | None] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__()
        if max_dollars is not None and spent is None:
            raise ValueError("max_dollars needs `spent`, which tells what the calls have cost")
        self.max_calls = max_calls
        self.max_seconds = max_seconds
        self.max_dollars = max_dollars
        self.spent = spent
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
        if reason := self.out_of_dollars():
            return ending("max_dollars", reason)
        return {"budget_calls": calls + 1}

    def out_of_dollars(self) -> str | None:
        """Why the dollar cap allows no further call, or None if it does."""
        if self.max_dollars is None or self.spent is None:
            return None
        spent = self.spent()
        if spent is None:
            return f"dollar limit of ${self.max_dollars:g}: {UNKNOWN_COST}"
        if spent >= self.max_dollars:
            return f"dollar limit of ${self.max_dollars:g} reached (${spent:.4f} spent)"
        return None
