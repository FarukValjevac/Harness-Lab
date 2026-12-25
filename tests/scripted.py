"""LangChain's fake chat model on a script: one line per step, deterministic and offline."""

from collections.abc import Iterable
from itertools import chain, repeat
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.exceptions import ModelError
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, BaseMessage, convert_to_openai_messages
from langchain_core.messages.tool import tool_call
from langchain_core.outputs import ChatResult
from pydantic import Field

Step = AIMessage | Exception


class ScriptedModel(GenericFakeChatModel):
    """Replays a script, raising the errors in it, and records what it was sent, in the OpenAI chat format."""

    calls: list[list[dict[str, Any]]] = Field(default_factory=list)
    free: bool = False
    """Whether its calls cost nothing, as those of a local model."""

    def __init__(self, script: Iterable[Step], name: str = "fake") -> None:
        steps = chain(script, repeat(ModelError("the script is exhausted")))
        super().__init__(messages=map(play, steps), name=name)

    def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
        return self

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        self.calls.append([dict(m) for m in convert_to_openai_messages(messages)])
        return super()._generate(messages, *args, **kwargs)


def free(script: Iterable[Step]) -> ScriptedModel:
    model = ScriptedModel(script)
    model.free = True
    return model


def play(step: Step) -> AIMessage:
    if isinstance(step, Exception):
        raise step
    return step.model_copy()  # the reply gets an id, and a scripted message may be used more than once


def say(text: str) -> AIMessage:
    """A final answer (no tool calls)."""
    return AIMessage(text)


def call(name: str, /, **arguments: Any) -> AIMessage:
    """A reply with a single tool call."""
    return AIMessage("", tool_calls=[tool_call(name=name, args=arguments, id=f"call_{name}")])


def used(reply: AIMessage, prompt: int, completion: int = 0) -> AIMessage:
    """The reply with the tokens it took."""
    usage = {"input_tokens": prompt, "output_tokens": completion, "total_tokens": prompt + completion}
    return reply.model_copy(update={"usage_metadata": usage})


class Events(BaseCallbackHandler):
    """What the parts report."""

    def __init__(self) -> None:
        self.seen: list[tuple[str, Any]] = []

    def on_custom_event(self, name: str, data: Any, **kwargs: Any) -> None:
        self.seen.append((name, data))
