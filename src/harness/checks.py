"""The checks of a code task: ruff, mypy, pytest and import rules, run in the workspace.

`CheckGate` in `parts/` decides when they run and what the agent reads about them.
"""

import ast
import tomllib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from harness.parts.check_gate import MAX_REPORT_LINES, Check, CheckResult, first_lines
from harness.tools.files import Workspace
from harness.tools.shell import Runner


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
