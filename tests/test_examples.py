"""Tests for `examples/drop_in.py`: the example runs on a fake model, no network, no real model."""

import sys
from pathlib import Path
from typing import Any

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, ToolMessage

sys.path.insert(0, str(Path(__file__).parent.parent / "examples"))

from drop_in import build_agent


class ScriptedChatModel(GenericFakeChatModel):
    """A fake model that accepts bound tools, so `create_agent` can use it."""

    def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
        return self


def tool_calling(text: str, call_id: str) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": "count_words", "args": {"text": text}, "id": call_id}])


def test_drop_in_agent_runs_on_a_fake_model() -> None:
    model = ScriptedChatModel(
        messages=iter(
            [
                tool_calling("the quick brown fox", "call-1"),
                AIMessage(content="That sentence has 4 words."),
            ]
        )
    )
    result = build_agent(model).invoke(
        {"messages": [{"role": "user", "content": "How many words are in 'the quick brown fox'?"}]}
    )
    assert result["messages"][-1].content == "That sentence has 4 words."
    tool_results = [m for m in result["messages"] if isinstance(m, ToolMessage)]
    assert tool_results and tool_results[0].content == "4"


def test_drop_in_agent_budget_ends_a_looping_model() -> None:
    looping = ScriptedChatModel(messages=iter(tool_calling("x", f"c-{n}") for n in range(50)))
    result = build_agent(looping).invoke({"messages": [{"role": "user", "content": "loop forever"}]})
    assert "budget" in result["messages"][-1].content.lower()


def test_drop_in_agent_tool_errors_reach_the_model() -> None:
    bad_call = AIMessage(content="", tool_calls=[{"name": "count_words", "args": {}, "id": "call-1"}])
    model = ScriptedChatModel(
        messages=iter([bad_call, AIMessage(content="The call failed; I need the text argument.")])
    )
    result = build_agent(model).invoke({"messages": [{"role": "user", "content": "count without arguments"}]})
    tool_results = [m for m in result["messages"] if isinstance(m, ToolMessage)]
    assert tool_results and tool_results[0].status == "error"
    assert result["messages"][-1].content == "The call failed; I need the text argument."
