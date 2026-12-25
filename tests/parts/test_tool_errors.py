import asyncio
from typing import Any

import pytest
from langchain.agents import create_agent
from langchain.tools import tool
from langchain_core.messages import HumanMessage, ToolMessage
from scripted import ScriptedModel, call, say

from harness.parts import ToolErrors
from harness.parts.tools import SandboxError, ToolError


@tool
def broken(expected: bool) -> str:
    """Always fails."""
    raise ToolError("no such file") if expected else ZeroDivisionError("oops")


@pytest.mark.parametrize("run_async", [False, True])
def test_a_tool_that_raises_returns_an_error_and_the_run_carries_on(run_async: bool) -> None:
    model = ScriptedModel([call("broken", expected=False), call("broken", expected=True), say("gave up")])
    agent = create_agent(model, [broken], middleware=[ToolErrors()])
    go: Any = {"messages": [HumanMessage("go")]}
    messages = (asyncio.run(agent.ainvoke(go)) if run_async else agent.invoke(go))["messages"]
    assert [(m.content, m.status) for m in messages if isinstance(m, ToolMessage)] == [
        ("error: broken failed unexpectedly: ZeroDivisionError: oops", "error"),
        ("error: no such file", "error"),
    ]
    assert messages[-1].text == "gave up"


def test_a_sandbox_that_cannot_run_ends_the_run() -> None:
    @tool
    def run_command() -> str:
        """Runs a command."""
        raise SandboxError("no docker")

    model = ScriptedModel([call("run_command"), say("gave up")])
    agent = create_agent(model, [run_command], middleware=[ToolErrors()])
    with pytest.raises(SandboxError, match="no docker"):
        agent.invoke({"messages": [HumanMessage("go")]})
    assert len(model.calls) == 1
