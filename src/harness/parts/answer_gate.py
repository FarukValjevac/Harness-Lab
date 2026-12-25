"""What the parts that judge a final answer share: `CheckGate`, `CitationGuard` and `Reviewer`."""

import asyncio
from abc import abstractmethod
from collections.abc import Sequence
from typing import Any, NotRequired

from langchain.agents.middleware import AgentMiddleware, AgentState, hook_config
from langchain_core.callbacks import dispatch_custom_event
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
from langgraph.runtime import Runtime

SAME_ANSWER = (
    "You gave the same answer again, so it will be rejected again for the same reason. "
    "Do something different first: use a tool to get what is missing, then answer."
)


def steps(messages: Sequence[AnyMessage]) -> int:
    """Model calls so far: each one adds one message."""
    return sum(isinstance(m, AIMessage) for m in messages)


class GateState(AgentState[Any]):
    """The last rejection, whichever gate it came from."""

    last_feedback: NotRequired[str]
    rejected_answer: NotRequired[str]


class AnswerGate[State: GateState](AgentMiddleware[State, Any, Any]):
    """Lets the agent finish only with an answer it accepts; otherwise sends the agent back to work.

    With several gates in the list the last one judges first, because `after_model` runs in reverse. The first
    one that objects wins, so cheap checks belong behind expensive ones.
    """

    state_schema = GateState  # type: ignore[assignment]

    @abstractmethod
    def judge(self, answer: str, state: State) -> dict[str, Any] | None:
        """None to accept the answer, else what changes in the state: at least the reason, as `last_feedback`."""

    def before_agent(self, state: State, runtime: Runtime[Any]) -> dict[str, Any] | None:
        return {"last_feedback": "", "rejected_answer": ""}

    @hook_config(can_jump_to=["model"])
    def after_model(self, state: State, runtime: Runtime[Any]) -> dict[str, Any] | None:
        reply = state["messages"][-1]
        if not isinstance(reply, AIMessage) or reply.tool_calls:
            return None
        answer = str(reply.text)
        rejection = self.judge(answer, state)
        if rejection is None:
            return None
        feedback, step = rejection["last_feedback"], steps(state["messages"])
        dispatch_custom_event("gate", {"step": step, "feedback": feedback})
        if answer.strip() and answer.strip() == state.get("rejected_answer"):  # same answer, same rejection
            dispatch_custom_event("stuck", {"step": step, "repeats": 2})
            feedback = f"{feedback}\n\n{SAME_ANSWER}"
        return {
            **rejection,
            "jump_to": "model",
            "messages": [HumanMessage(feedback)],
            "last_feedback": feedback,
            "rejected_answer": answer.strip(),
        }

    @hook_config(can_jump_to=["model"])
    async def aafter_model(self, state: State, runtime: Runtime[Any]) -> dict[str, Any] | None:
        return await asyncio.to_thread(self.after_model, state, runtime)  # checks and reviews can take minutes
