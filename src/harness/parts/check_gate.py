"""Computational checks on the agent's work: fast, deterministic, and run whether the agent wants it or not."""

import asyncio
from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from langchain.agents.middleware.types import ToolCallRequest
from langchain_core.callbacks import dispatch_custom_event
from langchain_core.messages import ToolMessage

from harness.parts.answer_gate import AnswerGate, GateState
from harness.parts.tools import truncate

MAX_REPORT_LINES = 25
EDIT_TOOLS = ("write_file", "edit_file")
CHECKS_FAILED = "Your work is not done yet: these checks fail."


@dataclass(frozen=True)
class CheckResult:
    name: str
    ok: bool
    report: str = ""


class Check(Protocol):
    name: str
    fast: bool
    """Quick enough to run after every edit."""

    def run(self) -> CheckResult: ...


def first_lines(text: str, limit: int = MAX_REPORT_LINES) -> str:
    lines = [line for line in text.strip().splitlines() if line.strip()]
    extra = f"\n… {len(lines) - limit} more lines" if len(lines) > limit else ""
    return "\n".join(lines[:limit]) + extra


def report_checks(results: Sequence[CheckResult]) -> None:
    dispatch_custom_event("checks", {"results": [{"name": r.name, "ok": r.ok, "report": r.report} for r in results]})


def failure_report(results: Sequence[CheckResult]) -> str:
    failed = [r for r in results if not r.ok]
    sections = [f"## {r.name} failed\n{r.report}" for r in failed]
    return (
        f"{CHECKS_FAILED}\n\n" + "\n\n".join(sections) + "\n\n"
        "Fix the problems, run the checks again, then give your final answer."
    )


class CheckGate(AnswerGate[GateState]):
    """The agent may only finish when every check passes.

    The fast checks also run after every successful call of one of the `edit_tools`; the model reads their
    result with the tool's own.
    """

    def __init__(self, checks: Sequence[Check], edit_tools: Collection[str] = EDIT_TOOLS) -> None:
        super().__init__()
        self.checks = checks
        self.fast = [c for c in checks if c.fast]
        self.edit_tools = edit_tools

    def judge(self, answer: str, state: GateState) -> dict[str, Any] | None:
        if not self.checks:
            return None
        results = [c.run() for c in self.checks]
        report_checks(results)
        return None if all(r.ok for r in results) else {"last_feedback": failure_report(results)}

    def wrap_tool_call(self, request: ToolCallRequest, handler: Callable[[ToolCallRequest], Any]) -> Any:
        return self._checked(request, handler(request))

    async def awrap_tool_call(
        self, request: ToolCallRequest, handler: Callable[[ToolCallRequest], Awaitable[Any]]
    ) -> Any:
        return await asyncio.to_thread(self._checked, request, await handler(request))

    def _checked(self, request: ToolCallRequest, result: Any) -> Any:
        """The tool's result, with that of the fast checks after a successful edit."""
        if not self.fast or request.tool_call["name"] not in self.edit_tools:
            return result
        if not isinstance(result, ToolMessage) or result.status == "error":
            return result
        failed = [r for r in (c.run() for c in self.fast) if not r.ok]
        if failed:
            reports = "\n".join(f"## {r.name}\n{r.report}" for r in failed)
            note = f"\n\nChecks after this edit found problems:\n{reports}"
        else:
            note = f"\n(checks after edit: {', '.join(c.name for c in self.fast)} ok)"
        return result.model_copy(update={"content": truncate(f"{result.text}{note}")})
