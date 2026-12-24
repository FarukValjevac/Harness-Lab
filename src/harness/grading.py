"""Graders the agent never sees. They decide whether a task was really done, independent of the harness.

- Code tasks: a hidden pytest file plus the workspace's own tests (no regressions).
- Research tasks: the grader fetches every cited source itself, re-runs the citation check and looks
  for the expected facts. A harness with citation checks switched off is graded the same way.
"""

import shutil
import tomllib
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from harness.citations import SOURCE_LINE, check_citations, clean_url
from harness.guides import TaskSpec, load_task
from harness.tools.base import ToolError
from harness.tools.shell import Runner
from harness.tools.web import PageCache, web_tools

HIDDEN_TEST = "tests/test_zz_hidden_grader.py"


@dataclass(frozen=True)
class Suite:
    root: Path

    @property
    def workspace(self) -> Path:
        return self.root / "workspace"

    def tasks(self, only: list[str] | None = None) -> list[TaskSpec]:
        specs = [load_task(p) for p in sorted((self.root / "tasks").glob("*.toml"))]
        return [s for s in specs if not only or s.id in only]

    def grader(self, task_id: str, suffix: str) -> Path:
        return self.root / "graders" / f"{task_id}{suffix}"

    def solution(self, task_id: str) -> Path:
        return self.root / "solutions" / f"{task_id}.toml"


@dataclass(frozen=True)
class Grade:
    passed: bool
    detail: str = ""


def fresh_copy(suite: Suite, target: Path) -> Path:
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(suite.workspace, target)
    return target


def apply_edits(workspace: Path, edits_file: Path) -> None:
    """Apply a solution: `[[edit]]` entries with file, old (optional) and new. No old = append."""
    for edit in tomllib.loads(edits_file.read_text())["edit"]:
        path = workspace / edit["file"]
        text = path.read_text()
        if "old" in edit:
            if text.count(edit["old"]) != 1:
                raise ValueError(f"{edits_file.name}: text to replace not found once in {edit['file']}")
            text = text.replace(edit["old"], edit["new"], 1)
        else:
            text = text.rstrip("\n") + "\n" + edit["new"]
        path.write_text(text)


def clear_hidden_test(workspace: Path) -> Path:
    """Remove whatever is at the hidden test's path, without following a link. Returns the path."""
    hidden = workspace / HIDDEN_TEST
    if hidden.parent.is_symlink():
        raise OSError(f"{hidden.parent.name} is a link")
    hidden.unlink(missing_ok=True)
    return hidden


def grade_code(suite: Suite, task: TaskSpec, workspace: Path, runner: Runner) -> Grade:
    test = suite.grader(task.id, ".py").read_bytes()
    try:
        clear_hidden_test(workspace).write_bytes(test)
        try:
            outcome = runner.run(["pytest", "-q", "--no-header", "-p", "no:cacheprovider"], workspace, 300)
        finally:
            clear_hidden_test(workspace)
    except OSError as exc:
        return Grade(False, f"the hidden test could not run: {exc}")
    if outcome.timed_out:
        return Grade(False, "tests timed out")
    summary = outcome.output.strip().splitlines()[-1:] or ["no output"]
    return Grade(outcome.exit_code == 0, summary[0])


def grade_research(suite: Suite, task: TaskSpec, answer: str, fetch: PageCache | None = None) -> Grade:
    cache = fetch or PageCache()
    if fetch is None:
        tools = {t.name: t for t in web_tools(cache)}
        fetch_page = tools["fetch_page"]
        for _, url in SOURCE_LINE.findall(answer):
            with suppress(ToolError):  # an unreachable source fails the citation check below
                fetch_page.run(fetch_page.args(url=clean_url(url)))
    cited = check_citations(answer, cache)
    if not cited.ok:
        return Grade(False, f"citations: {cited.report.splitlines()[0]}")
    groups = tomllib.loads(suite.grader(task.id, ".toml").read_text())["facts"]
    text = answer.lower()
    missing = [g[0] for g in groups if not any(phrase in text for phrase in g)]
    return Grade(not missing, f"missing facts: {', '.join(missing)}" if missing else "all facts present")


def load_suite(path: Path) -> Suite:
    if not (path / "tasks").is_dir() or not (path / "workspace").is_dir():
        raise ValueError(f"{path} is not a task suite (needs tasks/ and workspace/)")
    return Suite(path)


__all__ = ["Grade", "Suite", "apply_edits", "fresh_copy", "grade_code", "grade_research", "load_suite", "load_task"]
