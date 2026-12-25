"""Tests for `examples/drop_in.py`: the example runs on a fake model, no network, no real model."""

import asyncio
import sys
from pathlib import Path
from typing import Any

from langchain_core.messages import ToolMessage
from scripted import ScriptedModel, call, say

sys.path.insert(0, str(Path(__file__).parent.parent / "examples"))

from drop_in import build_agent


def test_drop_in_agent_runs_on_a_fake_model() -> None:
    model = ScriptedModel([call("count_words", text="the quick brown fox"), say("That sentence has 4 words.")])
    result = build_agent(model).invoke(
        {"messages": [{"role": "user", "content": "How many words are in 'the quick brown fox'?"}]}
    )
    assert result["messages"][-1].content == "That sentence has 4 words."
    tool_results = [m for m in result["messages"] if isinstance(m, ToolMessage)]
    assert tool_results and tool_results[0].content == "4"


def test_drop_in_agent_budget_ends_a_looping_model() -> None:
    looping = ScriptedModel([call("count_words", text="x")] * 50)
    result = build_agent(looping).invoke({"messages": [{"role": "user", "content": "loop forever"}]})
    assert result["status"] == "max_steps" and result["reason"] == "step limit of 10 reached"


def test_drop_in_agent_tool_errors_reach_the_model() -> None:
    model = ScriptedModel([call("count_words"), say("The call failed; I need the text argument.")])
    result = build_agent(model).invoke({"messages": [{"role": "user", "content": "count without arguments"}]})
    tool_results = [m for m in result["messages"] if isinstance(m, ToolMessage)]
    assert tool_results and tool_results[0].status == "error"
    assert result["messages"][-1].content == "The call failed; I need the text argument."


def test_drop_in_agent_tool_errors_reach_the_model_async() -> None:
    async def run() -> dict[str, Any]:
        model = ScriptedModel([call("count_words"), say("The call failed; I need the text argument.")])
        return await build_agent(model).ainvoke({"messages": [{"role": "user", "content": "count without arguments"}]})

    result = asyncio.run(run())
    tool_results = [m for m in result["messages"] if isinstance(m, ToolMessage)]
    assert tool_results and tool_results[0].status == "error"
    assert result["messages"][-1].content == "The call failed; I need the text argument."
