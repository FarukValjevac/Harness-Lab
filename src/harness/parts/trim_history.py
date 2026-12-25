"""Cuts the model's own long replies in what it reads back."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage

MAX_HISTORY_CHARS = 1_500
"""Long prose from the model (often repetition) is cut in the history so the context stays useful."""


def signs_history(model: BaseChatModel) -> bool:
    """Whether the model is Claude on Anthropic's API, which signs its thinking together with all that came before.

    It refuses thinking that comes back after another system prompt, other tools or a changed message. A reply that
    is cut loses its thinking.
    """
    return model._llm_type == "anthropic-chat"


def trimmed(message: AnyMessage) -> AnyMessage:
    text = message.text
    if not isinstance(message, AIMessage) or len(text) <= MAX_HISTORY_CHARS:
        return message
    cut = len(text) - MAX_HISTORY_CHARS
    return message.model_copy(update={"content": f"{text[:MAX_HISTORY_CHARS]}\n… [{cut} characters of your reply cut]"})


class TrimHistory(AgentMiddleware[Any, Any, Any]):
    """Shows the model its own long replies cut short. The state keeps them whole.

    Claude on Anthropic's API reads them whole, see `signs_history`.
    """

    def wrap_model_call(
        self, request: ModelRequest[Any], handler: Callable[[ModelRequest[Any]], ModelResponse[Any]]
    ) -> ModelResponse[Any]:
        return handler(self._trimmed(request))

    async def awrap_model_call(
        self, request: ModelRequest[Any], handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]]
    ) -> ModelResponse[Any]:
        return await handler(self._trimmed(request))

    def _trimmed(self, request: ModelRequest[Any]) -> ModelRequest[Any]:
        if signs_history(request.model):
            return request
        return request.override(messages=[trimmed(m) for m in request.messages])
