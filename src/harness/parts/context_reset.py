"""Ends a session before its context window overflows, with a note for the session that continues the work."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, NotRequired

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse, hook_config
from langchain.agents.middleware.types import ExtendedModelResponse
from langchain_core.callbacks import dispatch_custom_event
from langchain_core.exceptions import ModelError
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.runtime import Runtime
from langgraph.types import Command

from harness.parts.answer_gate import steps
from harness.parts.ending import NOT_ENDED, EndState, ending
from harness.parts.trim_history import signs_history, trimmed

HANDOFF = (
    "Your context is almost full, so this session ends now and a fresh one continues your work. "
    "Write a short handoff note for it: what is done, what is left, and anything you learned "
    "(file names, errors, decisions). Reply with the note only, no tool calls."
)


def prompt_tokens(message: AIMessage) -> int:
    return message.usage_metadata["input_tokens"] if message.usage_metadata else 0


class ContextState(EndState):
    """The system prompt as the model last read it, with what other parts added."""

    context_system: NotRequired[SystemMessage | None]


class ContextReset(AgentMiddleware[ContextState, Any, Any]):
    """Asks the model for a handoff note and ends the run, once a prompt has reached `reset_at_tokens`.

    The state then has the `status` "reset" and the note as `answer`. Start a new run with it, on a new thread: the
    old one still has the long history and would reset again at once. The note is asked with the agent's own system
    prompt: parts that add to that belong before this one in the list.

    `may_reset()` is asked before the note is; when False the run goes on, for example to a `Budget` that ends it.
    `call_record(reply)` describes the call for the note in the "reset" event, for example its cost.
    """

    state_schema = ContextState

    def __init__(
        self,
        model: BaseChatModel,
        reset_at_tokens: int,
        *,
        call_record: Callable[[AIMessage], dict[str, Any] | None] = lambda reply: None,
        may_reset: Callable[[], bool] = lambda: True,
    ) -> None:
        super().__init__()
        self.model = model
        self.reset_at_tokens = reset_at_tokens
        self.call_record = call_record
        self.may_reset = may_reset
        self.tools: Sequence[Any] = ()
        """The tools of the last model call."""

    def before_agent(self, state: ContextState, runtime: Runtime[Any]) -> dict[str, Any] | None:
        return dict(NOT_ENDED)

    def wrap_model_call(
        self, request: ModelRequest[Any], handler: Callable[[ModelRequest[Any]], ModelResponse[Any]]
    ) -> ExtendedModelResponse[Any]:
        return self._remembered(request, handler(request))

    async def awrap_model_call(
        self, request: ModelRequest[Any], handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]]
    ) -> ExtendedModelResponse[Any]:
        return self._remembered(request, await handler(request))

    def _remembered(self, request: ModelRequest[Any], response: ModelResponse[Any]) -> ExtendedModelResponse[Any]:
        self.tools = request.tools
        return ExtendedModelResponse(response, Command(update={"context_system": request.system_message}))

    @hook_config(can_jump_to=["end"])
    def before_model(self, state: ContextState, runtime: Runtime[Any]) -> dict[str, Any] | None:
        messages = state["messages"]
        tokens = next((prompt_tokens(m) for m in reversed(messages) if isinstance(m, AIMessage)), 0)
        if tokens < self.reset_at_tokens or not self.may_reset():
            return None
        system = state.get("context_system")
        call = None
        try:
            if signs_history(self.model):  # the same request as before, with one message more
                model, history = self.model.bind_tools(self.tools), messages
            else:  # without tools: a small model would call one instead of writing the note
                model, history = self.model, [trimmed(m) for m in messages]
            reply = model.invoke([*([system] if system else []), *history, HumanMessage(HANDOFF)])
            note, call = reply.text.strip(), self.call_record(reply)
        except ModelError as exc:
            note = f"(no handoff note: {exc})"
        event = {"step": steps(messages), "prompt_tokens": tokens, "note": note, "call": call}
        dispatch_custom_event("reset", event)
        return ending("reset", f"context reached {tokens} tokens", note)

    @hook_config(can_jump_to=["end"])
    async def abefore_model(self, state: ContextState, runtime: Runtime[Any]) -> dict[str, Any] | None:
        return await asyncio.to_thread(self.before_model, state, runtime)  # writing the note can take minutes
