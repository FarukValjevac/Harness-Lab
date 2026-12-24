"""Sensors: checks that run on the agent's work and feed problems back before it may finish.

Computational checks (ruff, mypy, pytest, import rules) are fast and deterministic. The reviewer
agent in `reviewer.py` is the inferential counterpart.
"""

import ast
import tomllib
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from langchain_core.tools import StructuredTool

from harness.tools.base import truncate
from harness.tools.files import Workspace
from harness.tools.shell import Runner

MAX_REPORT_LINES = 25


@dataclass(frozen=True)
class CheckResult:
    name: str
    ok: bool
    report: str = ""


class Check(Protocol):
    name: str
    fast: bool

    def run(self) -> CheckResult: ...


def first_lines(text: str, limit: int = MAX_REPORT_LINES) -> str:
    lines = [line for line in text.strip().splitlines() if line.strip()]
    extra = f"\n… {len(lines) - limit} more lines" if len(lines) > limit else ""
    return "\n".join(lines[:limit]) + extra


@dataclass
class CommandCheck:
    """A check that passes when a command exits with 0, run in the same sandbox as the agent."""

    name: str
    argv: list[str]
    ws: Workspace
    runner: Runner
    fast: bool = False
    timeout: float = 180.0
    tail: bool = False
    """Keep the end of the output (pytest puts the summary last)."""

    def run(self) -> CheckResult:
        outcome = self.runner.run(self.argv, self.ws.root, self.timeout)
        if outcome.timed_out:
            return CheckResult(self.name, False, f"{self.name} did not finish within {self.timeout:.0f}s")
        if outcome.exit_code == 0:
            return CheckResult(self.name, True)
        text = outcome.output
        if self.tail:
            text = "\n".join(text.strip().splitlines()[-MAX_REPORT_LINES:])
        return CheckResult(self.name, False, first_lines(text))


@dataclass(frozen=True)
class ImportRule:
    module: str
    must_not_import: list[str]


def load_import_rules(ws: Workspace) -> list[ImportRule]:
    """Architecture rules live in the workspace, in `harness-rules.toml`:

    [[imports]]
    module = "shop.domain"
    must_not_import = ["shop.web", "httpx"]
    """
    path = ws.root / "harness-rules.toml"
    if not (ws.contains(path) and path.is_file()):
        return []
    data = tomllib.loads(path.read_text())
    return [ImportRule(r["module"], list(r["must_not_import"])) for r in data.get("imports", [])]


def module_name(ws: Workspace, path: Path) -> str:
    parts = list(path.relative_to(ws.root).with_suffix("").parts)
    if parts and parts[0] == "src":
        parts = parts[1:]
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def imported_modules(source: str) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module)
    return names


def _within(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


@dataclass
class ImportRuleCheck:
    """Architecture fitness: modules may not import what their rules forbid."""

    ws: Workspace
    name: str = "imports"
    fast: bool = True

    def run(self) -> CheckResult:
        rules = load_import_rules(self.ws)
        problems = []
        for path in self.ws.files(self.ws.root):
            if path.suffix != ".py":
                continue
            module = module_name(self.ws, path)
            try:
                imports = imported_modules(path.read_text())
            except SyntaxError:
                continue  # ruff and pytest report syntax errors
            for rule in rules:
                if not _within(module, rule.module):
                    continue
                for name in sorted(imports):
                    banned = next((b for b in rule.must_not_import if _within(name, b)), None)
                    if banned:
                        problems.append(f"{self.ws.relative(path)}: {rule.module} must not import {banned} ({name})")
        return CheckResult(self.name, not problems, first_lines("\n".join(problems)))


def standard_checks(names: Iterable[str], ws: Workspace, runner: Runner) -> list[Check]:
    available: dict[str, Callable[[], Check]] = {
        "ruff": lambda: CommandCheck("ruff", ["ruff", "check", "--output-format=concise", "."], ws, runner, fast=True),
        "mypy": lambda: CommandCheck("mypy", ["mypy", "."], ws, runner),
        "pytest": lambda: CommandCheck("pytest", ["pytest", "-q", "-x", "--no-header"], ws, runner, tail=True),
        "imports": lambda: ImportRuleCheck(ws),
    }
    return [available[n]() for n in names]


def run_checks(checks: Sequence[Check]) -> list[CheckResult]:
    return [c.run() for c in checks]


CHECKS_FAILED = "Your work is not done yet: these checks fail."


def failure_report(results: Sequence[CheckResult]) -> str:
    failed = [r for r in results if not r.ok]
    sections = [f"## {r.name} failed\n{r.report}" for r in failed]
    return (
        f"{CHECKS_FAILED}\n\n" + "\n\n".join(sections) + "\n\n"
        "Fix the problems, run the checks again, then give your final answer."
    )


def checks_gate(
    checks: Sequence[Check],
    on_result: Callable[[list[CheckResult]], None] = lambda _: None,
) -> Callable[[str], str | None]:
    """A finish gate: the agent may only finish when every check passes."""

    def gate(answer: str) -> str | None:
        results = run_checks(checks)
        on_result(results)
        return None if all(r.ok for r in results) else failure_report(results)

    return gate


def check_after_edit(tools: Sequence[StructuredTool], checks: Sequence[Check]) -> list[StructuredTool]:
    """Append the result of the fast checks to the output of every file-changing tool."""
    fast = [c for c in checks if c.fast]
    if not fast:
        return list(tools)

    def wrap(tool: StructuredTool) -> StructuredTool:
        edit = tool.func
        assert edit is not None

        def run(**arguments: Any) -> str:
            output = edit(**arguments)
            failed = [r for r in run_checks(fast) if not r.ok]
            if not failed:
                return truncate(f"{output}\n(checks after edit: {', '.join(c.name for c in fast)} ok)")
            return truncate(
                output
                + "\n\nChecks after this edit found problems:\n"
                + "\n".join(f"## {r.name}\n{r.report}" for r in failed)
            )

        return tool.model_copy(update={"func": run})

    return [wrap(t) if t.name in {"write_file", "edit_file"} else t for t in tools]
