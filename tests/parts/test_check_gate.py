import asyncio
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware
from langchain.tools import tool
from langchain_core.messages import HumanMessage
from scripted import Events, ScriptedModel, call, say

from harness.parts import Check, CheckGate, CheckResult, ToolErrors
from harness.tools.files import Workspace, file_tools


class Scripted:
    """A check with prepared reports: an empty one passes."""

    def __init__(self, name: str, *reports: str, fast: bool = False) -> None:
        self.name = name
        self.fast = fast
        self.reports = list(reports)

    def run(self) -> CheckResult:
        report = self.reports.pop(0)
        return CheckResult(self.name, not report, report)


@tool
def write_file(path: str) -> str:
    """Write a file."""
    if path == "closed":
        raise OSError("cannot write")
    return f"wrote {path}"


@tool
def list_files() -> str:
    """List the files."""
    return "a.py"


def agent(model: ScriptedModel, gate: CheckGate) -> Any:
    parts: list[AgentMiddleware[Any, Any, Any]] = [ToolErrors(), gate]
    return create_agent(model, [write_file, list_files], middleware=parts)


def run(checks: Sequence[Check], *script: Any, **options: Any) -> tuple[dict[str, Any], ScriptedModel]:
    model = ScriptedModel(script)
    return agent(model, CheckGate(checks, **options)).invoke({"messages": [HumanMessage("go")]}), model


def test_agent_cannot_finish_while_checks_fail() -> None:
    checks = [Scripted("ruff", "", ""), Scripted("pytest", "1 failed", "")]
    result, model = run(checks, say("done"), call("list_files"), say("done now"))
    assert result["messages"][-1].text == "done now"
    assert model.calls[1][-1]["content"] == (
        "Your work is not done yet: these checks fail.\n\n## pytest failed\n1 failed\n\n"
        "Fix the problems, run the checks again, then give your final answer."
    )


def test_fast_checks_run_after_each_edit() -> None:
    checks = [Scripted("imports", "", "must not import httpx", "", fast=True), Scripted("pytest", "")]
    edits = call("write_file", path="a.py"), call("write_file", path="b.py"), call("list_files")
    _, model = run(checks, *edits, say("done"))
    assert [m["content"] for m in model.calls[-1] if m["role"] == "tool"] == [
        "wrote a.py\n(checks after edit: imports ok)",
        "wrote b.py\n\nChecks after this edit found problems:\n## imports\nmust not import httpx",
        "a.py",
    ]


def test_a_failed_edit_is_not_checked() -> None:
    _, model = run([Scripted("imports", "", fast=True)], call("write_file", path="closed"), say("done"))
    assert model.calls[1][-1]["content"] == "error: write_file failed unexpectedly: OSError: cannot write"


def test_an_edit_that_the_tool_refuses_is_not_checked(tmp_path: Path) -> None:
    model = ScriptedModel([call("edit_file", path="a.py", old="x", new="y"), say("done")])
    gate = CheckGate([Scripted("imports", "", fast=True)])
    create_agent(model, file_tools(Workspace(tmp_path)), middleware=[gate]).invoke({"messages": [HumanMessage("go")]})
    refusal = model.calls[1][-1]["content"]
    assert refusal.startswith("error: ") and "checks after edit" not in refusal


def test_checks_after_an_edit_can_be_switched_off() -> None:
    _, model = run([Scripted("imports", "", fast=True)], call("write_file", path="a.py"), say("done"), edit_tools=())
    assert model.calls[1][-1]["content"] == "wrote a.py"


def test_without_checks_every_answer_is_accepted_and_nothing_is_reported() -> None:
    events, model = Events(), ScriptedModel([call("write_file", path="a.py"), say("done")])
    result = agent(model, CheckGate([])).invoke({"messages": [HumanMessage("go")]}, {"callbacks": [events]})
    assert result["messages"][-1].text == "done" and events.seen == []
    assert model.calls[1][-1]["content"] == "wrote a.py"


def test_an_agent_that_runs_async_is_checked_too() -> None:
    model = ScriptedModel([call("write_file", path="a.py"), say("done"), say("done now")])
    gate = CheckGate([Scripted("imports", "", "bad import", "", fast=True)])
    asyncio.run(agent(model, gate).ainvoke({"messages": [HumanMessage("go")]}))
    assert model.calls[1][-1]["content"].endswith("(checks after edit: imports ok)")
    assert "## imports failed\nbad import" in model.calls[2][-1]["content"]


def test_checks_after_an_edit_do_not_run_on_the_event_loop() -> None:
    threads: list[threading.Thread] = []

    class Noted(Scripted):
        def run(self) -> CheckResult:
            threads.append(threading.current_thread())
            return super().run()

    model = ScriptedModel([call("write_file", path="a.py"), say("done")])
    gate = CheckGate([Noted("imports", "", "", fast=True)])
    asyncio.run(agent(model, gate).ainvoke({"messages": [HumanMessage("go")]}))
    assert len(threads) == 2 and threading.main_thread() not in threads


def test_other_projects_can_read_the_events() -> None:
    model = ScriptedModel([say("done"), say("done now")])
    events: list[tuple[str, Any]] = []

    async def stream() -> None:
        started = agent(model, CheckGate([Scripted("pytest", "1 failed", "")]))
        async for event in started.astream_events({"messages": [HumanMessage("go")]}, version="v2"):
            if event["event"] == "on_custom_event":
                events.append((event["name"], event["data"].get("step")))

    asyncio.run(stream())
    assert events == [("checks", None), ("gate", 1), ("checks", None)]
