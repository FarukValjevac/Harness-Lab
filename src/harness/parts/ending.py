"""How a part ends a run before the agent has given its final answer."""

from typing import Any, NotRequired

from langchain.agents.middleware import AgentState


class EndState(AgentState[Any]):
    """Why a part ended the run; empty when none did."""

    status: NotRequired[str]
    reason: NotRequired[str]
    answer: NotRequired[str]
    """What the part leaves behind, such as a handoff note."""


NOT_ENDED = {"status": "", "reason": "", "answer": ""}
"""The state at the start of a run, so that a thread's earlier run leaves nothing behind."""


def ending(status: str, reason: str, answer: str = "") -> dict[str, Any]:
    return {"jump_to": "end", "status": status, "reason": reason, "answer": answer}
