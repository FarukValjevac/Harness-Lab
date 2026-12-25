import asyncio
from typing import Any

import pytest
from langchain.agents import create_agent
from langchain.tools import tool
from langchain_core.messages import HumanMessage
from scripted import ScriptedModel, call, say

from harness.parts import TrimHistory
from harness.parts.trim_history import MAX_HISTORY_CHARS


@tool
def look() -> str:
    """Look around."""
    return "x" * 2 * MAX_HISTORY_CHARS


@pytest.mark.parametrize("run_async", [False, True])
def test_the_model_reads_its_long_replies_cut_short(run_async: bool) -> None:
    long = say("w" * (MAX_HISTORY_CHARS + 7)).model_copy(update={"tool_calls": call("look").tool_calls})
    model = ScriptedModel([long, say("done")])
    agent = create_agent(model, [look], middleware=[TrimHistory()])
    go: Any = {"messages": [HumanMessage("go")]}
    result = asyncio.run(agent.ainvoke(go)) if run_async else agent.invoke(go)
    _, reply, output = model.calls[1]
    assert reply["content"] == "w" * MAX_HISTORY_CHARS + "\n… [7 characters of your reply cut]"
    assert len(output["content"]) == 2 * MAX_HISTORY_CHARS  # only the model's own words
    assert len(result["messages"][1].text) == MAX_HISTORY_CHARS + 7
