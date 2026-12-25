"""Learn from failures: classify what went wrong across traces and turn repeat problems into rules.

This is "engineer the harness" made routine: every time the agent fails the same way twice, propose a
change to its environment so it doesn't fail that way again. A human decides what gets added.
"""

import re
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from harness.parts.budget import UNKNOWN_COST
from harness.repo import git
from harness.tools.files import Workspace
from harness.trace import read_trace

RULES: dict[str, str] = {
    "edit-miss": "Read a file with read_file before editing it, and copy the text to replace exactly.",
    "refused-command": "Only run the programs listed for run_command; there is no shell (no pipes, no &&).",
    "invalid-arguments": "Call tools with exactly the arguments their description lists.",
    "stuck": "If a tool call fails twice, stop, read the error message and try a different approach.",
    "check:ruff": "Run `ruff check .` before you finish and fix every finding.",
    "check:mypy": "Give every new function full type hints and run `mypy .` before you finish.",
    "check:pytest": "Run `pytest -q` after every change and fix failing tests before you finish.",
    "check:imports": "Respect the import rules in harness-rules.toml (core must not import the CLI).",
    "check:citations": "Fetch every page before you cite it, and copy quotes exactly from the page.",
    "review-reject": "Add a test for every new behaviour and do not change code the task does not mention.",
    "step-limit": "Work in small steps: read only the files you need and run the tests early.",
}

TOOL_ERRORS = {
    "was not found in": "edit-miss",
    "is not allowed": "refused-command",
    "invalid arguments": "invalid-arguments",
    "unknown tool": "invalid-arguments",
    "not valid JSON": "invalid-arguments",
}
"""The category of a failed tool call, by the words in its error."""


@dataclass
class Failure:
    category: str
    trace: Path
    example: str


@dataclass
class Report:
    runs: int = 0
    failed_runs: int = 0
    failures: list[Failure] = field(default_factory=list)

    def counts(self) -> Counter[str]:
        return Counter(f.category for f in self.failures)


def classify(record: dict[str, Any]) -> tuple[str, str] | None:
    """(category, example) for a trace event that shows a problem, else None."""
    event = record["event"]
    if event == "tool" and not record["ok"]:
        for words, category in TOOL_ERRORS.items():
            # not simply the first line: a warning may stand in front of the error
            if line := next((line for line in record["output"].splitlines() if words in line), None):
                return category, f"{record['name']}: {line}" if category == "edit-miss" else line
        return None
    if event == "checks":
        failed = [r for r in record["results"] if not r["ok"]]
        if failed:
            first = failed[0]
            return f"check:{first['name']}", (first["report"].splitlines() or [""])[0]
    if event == "review" and record["verdict"] == "reject":
        return "review-reject", "; ".join(record["reasons"])[:200]
    if event == "stuck":
        return "stuck", f"repeated a failing call {record['repeats']} times"
    if event == "crash":
        return "crash", record["error"]  # a bug, which no rule for the agent can fix
    if event == "stop" and record["status"] == "max_dollars" and record["reason"].endswith(UNKNOWN_COST):
        return "unknown-cost", record["reason"]  # a price is missing, which no rule for the agent can fix
    if event == "stop" and record["status"] in ("max_steps", "timeout", "max_dollars"):
        return "step-limit", record["reason"]
    return None


def unfinished(records: Iterable[dict[str, Any]]) -> bool:
    """Whether the last session of any feature ended without finishing: a job goes on after a feature that failed."""
    feature, endings = "", {}
    for record in records:
        if record["event"] == "feature":
            feature = record["id"]
        elif record["event"] in ("stop", "crash"):
            endings[feature] = record.get("status", "crash")
    return any(status != "done" for status in endings.values())


def analyse(traces: Iterable[Path]) -> Report:
    report = Report()
    for path in traces:
        records = read_trace(path)
        report.runs += 1
        if unfinished(records):
            report.failed_runs += 1
        seen: set[str] = set()
        for record in records:
            found = classify(record)
            if found and found[0] not in seen:  # count each category once per run
                seen.add(found[0])
                report.failures.append(Failure(found[0], path, found[1]))
    return report


def failures_markdown(report: Report, base: Path) -> str:
    lines = [
        "# Failures",
        "",
        f"{report.runs} runs analysed, {report.failed_runs} did not finish.",
        "",
        "| Category | Runs | Example |",
        "|---|---|---|",
    ]
    for category, count in report.counts().most_common():
        failure = next(f for f in report.failures if f.category == category)
        example = re.sub(r"\s+", " ", failure.example).replace("|", "\\|")[:120]
        link = (
            failure.trace.with_suffix(".html").relative_to(base)
            if failure.trace.is_relative_to(base)
            else failure.trace
        )
        lines.append(f"| {category} | {count} | {example} ([trace]({link})) |")
    return "\n".join(lines) + "\n"


def proposals(report: Report, min_runs: int = 2) -> list[tuple[str, int, str]]:
    """(category, runs, rule) for every category that failed often enough and has a known fix."""
    return [(c, n, RULES[c]) for c, n in report.counts().most_common() if n >= min_runs and c in RULES]


LESSONS_HEADING = "## Lessons learned"


def add_lessons(agents_md: Path, rules: list[str]) -> list[str]:
    """Append rules that are not in AGENTS.md yet. Returns the ones that were added."""
    text = agents_md.read_text() if agents_md.exists() else ""
    new = [r for r in rules if r not in text]
    if not new:
        return []
    if LESSONS_HEADING not in text:
        text = text.rstrip("\n") + f"\n\n{LESSONS_HEADING}\n"
    agents_md.write_text(text.rstrip("\n") + "\n" + "".join(f"- {r}\n" for r in new))
    return new


def accept_lessons(
    report: Report,
    workspace: Path,
    ask: Callable[[str], str] = input,
    min_runs: int = 2,
) -> list[str]:
    """Ask about each proposal; add accepted rules to AGENTS.md and commit only that file."""
    agents_md = Workspace(workspace).resolve("AGENTS.md")
    accepted = []
    for category, runs, rule in proposals(report, min_runs):
        answer = ask(f"[{category}, {runs} runs] add to AGENTS.md: “{rule}” [y/N] ")
        if answer.strip().lower() in ("y", "yes"):
            accepted.append(rule)
    added = add_lessons(agents_md, accepted)
    if added and git(workspace, "rev-parse", "--git-dir").returncode == 0:
        git(
            workspace,
            "commit",
            "-q",
            "-m",
            f"docs: add {len(added)} lesson(s) learned from failed runs to AGENTS.md",
            "--",
            "AGENTS.md",
        )
    return added
