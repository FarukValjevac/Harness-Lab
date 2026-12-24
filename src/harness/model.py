"""A scripted chat model for tests: deterministic and offline."""

from collections.abc import Callable, Sequence
from typing import Any

from langchain_core.exceptions import ModelError
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, convert_to_openai_messages
from langchain_core.messages.tool import tool_call
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import PrivateAttr

Step = AIMessage | Callable[[list[BaseMessage]], AIMessage]


class FakeModel(BaseChatModel):
    """Replays scripted replies and records what it was sent, in the OpenAI chat format."""

    _script: list[Step] = PrivateAttr()
    _calls: list[list[dict[str, Any]]] = PrivateAttr(default_factory=list)

    def __init__(self, script: Sequence[Step], name: str = "fake") -> None:
        super().__init__(name=name)
        self._script = list(script)

    @property
    def calls(self) -> list[list[dict[str, Any]]]:
        return self._calls

    @property
    def _llm_type(self) -> str:
        return "fake"

    def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
        return self

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        self._calls.append([dict(m) for m in convert_to_openai_messages(messages)])
        if not self._script:
            raise ModelError("FakeModel script is exhausted")
        step = self._script.pop(0)
        reply = step if isinstance(step, AIMessage) else step(messages)
        # a copy: the reply gets an id, and a scripted message may be used more than once
        return ChatResult(generations=[ChatGeneration(message=reply.model_copy())])


def say(text: str) -> AIMessage:
    """A final answer (no tool calls)."""
    return AIMessage(text)


def call(name: str, **arguments: Any) -> AIMessage:
    """A reply with a single tool call."""
    return AIMessage("", tool_calls=[tool_call(name=name, args=arguments, id=f"call_{name}")])
