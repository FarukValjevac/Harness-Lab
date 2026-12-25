"""Graders the agent never sees. They decide whether a task was really done, independent of the harness.

- Code tasks: a hidden pytest file plus the workspace's own tests (no regressions).
- Research tasks: the grader fetches every cited source itself, re-runs the citation check and looks
  for the expected facts. A harness with citation checks switched off is graded the same way.
"""

import shutil
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, get_args

from pydantic import BaseModel, TypeAdapter

from harness.checks import CommandCheck, standard_checks
from harness.parts.citations import SOURCE_LINE, check_citations, clean_url
from harness.task import TaskSpec, load_task
from harness.tools.files import SKIP_DIRS, Workspace
from harness.tools.shell import Runner
from harness.tools.web import PageCache, web_tools

HIDDEN_TEST = "tests/test_zz_hidden_grader.py"
NO_TESTS_RAN = 5
"""pytest's exit code for a file without tests, or where all are skipped."""


HELD_OUT = "held-out"
"""The split, and the folder with its answers: whoever improves the harness sees only the scores."""
Split = Literal["eval", "held-out", "tiny"]
SPLITS = TypeAdapter(dict[Split, list[str]])


class ResearchGrader(BaseModel):
    """`graders/<id>.toml` of a research task."""

    facts: list[list[str]]
    """What the answer has to say: for each fact, the phrases of which one is enough."""
    reference: str = ""
    """A right answer with its sources, for the judge. Without it the judge does not grade the task."""


@dataclass(frozen=True)
class Suite:
    root: Path
    project: Path | None = None
    """The practice project, for tasks that are not next to it. None: the suite's own `workspace/`."""

    @property
    def workspace(self) -> Path:
        return self.project or self.root / "workspace"

    def tasks(self, only: list[str] | None = None) -> list[TaskSpec]:
        specs = [load_task(p) for p in sorted((self.root / "tasks").glob("*.toml"))]
        return [s for s in specs if not only or s.id in only]

    def splits(self) -> dict[Split, list[str]]:
        """The ids of the tasks in each split."""
        splits = SPLITS.validate_python(tomllib.loads((self.root / "splits.toml").read_text()))
        if missing := [name for name in get_args(Split) if name not in splits]:
            raise ValueError(f"splits.toml: {', '.join(missing)} is missing")
        return splits

    def grader(self, task_id: str, suffix: str) -> Path:
        return self._answer("graders", f"{task_id}{suffix}")

    def hidden_tests(self, task: TaskSpec) -> dict[str, Path]:
        """Each step of a task with its hidden tests. A job has a file for every feature, `<job>.<feature>.py`."""
        suffixes = {step.id: f".{step.id}.py" if task.features else ".py" for step in task.steps}
        return {step: self.grader(task.id, suffix) for step, suffix in suffixes.items()}

    def research_grader(self, task_id: str) -> ResearchGrader:
        return ResearchGrader.model_validate(tomllib.loads(self.grader(task_id, ".toml").read_text()))

    def solution(self, task_id: str) -> Path:
        return self._answer("solutions", f"{task_id}.toml")

    def setup(self, task_id: str) -> Path:
        """What a task changes in the project before the agent starts, such as a planted bug. Most have none."""
        return self._answer("setups", f"{task_id}.toml")

    def _answer(self, folder: str, name: str) -> Path:
        """A file that gives a task's answer away. Those of held-out tasks are in a folder of their own."""
        held_out = self.root / HELD_OUT / folder / name
        return held_out if held_out.exists() else self.root / folder / name

    def origin(self, task_id: str) -> Path:
        """The kind of a hard task and how it was made."""
        return self.root / "origins" / f"{task_id}.toml"


@dataclass(frozen=True)
class Grade:
    passed: bool
    detail: str = ""
    output: str = ""
    """What the hidden tests printed. For whoever writes or studies tasks, never for the agent."""
    no_tests: bool = False
    """No test ran. Such hidden tests cannot fail anybody."""


def fresh_copy(suite: Suite, target: Path, task: TaskSpec | None = None) -> Path:
    """The practice project as the agent finds it, with the task's setup if it has one."""
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(suite.workspace, target, ignore=shutil.ignore_patterns(*SKIP_DIRS))
    if task and suite.setup(task.id).exists():
        apply_edits(target, suite.setup(task.id))
    return target


def apply_edits(workspace: Path, edits_file: Path) -> None:
    """Apply a solution or a setup: `[[edit]]` entries with file, old (optional) and new.

    No old = append, or create the file.
    """
    ws = Workspace(workspace)
    for edit in tomllib.loads(edits_file.read_text())["edit"]:
        path = ws.resolve(edit["file"])
        if not path.exists() and "old" not in edit:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(edit["new"])
            continue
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
    # Python takes a file of the same size, written in the same second, for the one it has compiled
    compiled = hidden.parent / "__pycache__"
    if not compiled.is_symlink():
        for old in compiled.glob(f"{hidden.stem}.*"):
            old.unlink()
    return hidden


def grade_code(suite: Suite, task: TaskSpec, workspace: Path, runner: Runner, *, hidden_only: bool = False) -> Grade:
    """Run the hidden tests with the workspace's own, or alone. A job passes when those of every feature do."""
    tests = suite.hidden_tests(task)
    grades = {
        step: _run_hidden(test, workspace, runner, alone=hidden_only or number > 0)
        for number, (step, test) in enumerate(tests.items())
    }
    failed = {step: grade for step, grade in grades.items() if not grade.passed}
    if not task.features or not failed:
        return next(iter((failed or grades).values()))
    return Grade(
        False,
        f"{len(failed)} of {len(grades)} features fail: " + "; ".join(f"{s}: {g.detail}" for s, g in failed.items()),
        "\n".join(f"{step}:\n{grade.output}" for step, grade in failed.items()),
    )


def _run_hidden(test_file: Path, workspace: Path, runner: Runner, *, alone: bool) -> Grade:
    only = [HIDDEN_TEST] if alone else []
    test = test_file.read_bytes()
    try:
        clear_hidden_test(workspace).write_bytes(test)
        try:
            outcome = runner.run(["pytest", "-q", "--no-header", "-p", "no:cacheprovider", *only], workspace, 300)
        finally:
            clear_hidden_test(workspace)
    except OSError as exc:
        return Grade(False, f"the hidden test could not run: {exc}")
    if outcome.timed_out:
        return Grade(False, "tests timed out")
    summary = outcome.output.strip().splitlines()[-1:] or ["no output"]
    return Grade(outcome.exit_code == 0, summary[0], outcome.output, outcome.exit_code == NO_TESTS_RAN)


def broken_rule(suite: Suite, task: TaskSpec, runner: Runner, scratch: Path) -> str:
    """How a code task breaks the rule for the hard ones, or "": the reference solution passes the hidden tests and the
    project's checks, its format check among them, and the untouched project fails the hidden tests, whatever its own
    tests say. The easy tasks are not formatted; `tests/test_grading.py` has the rule for them."""
    untouched = fresh_copy(suite, scratch / "untouched", task)
    for step, test in suite.hidden_tests(task).items():
        grade = _run_hidden(test, untouched, runner, alone=True)
        if grade.passed or grade.no_tests:
            return "the hidden tests pass without the solution" + (f": {step}" if task.features else "")
    solved = fresh_copy(suite, scratch / "solved", task)
    apply_edits(solved, suite.solution(task.id))
    for hidden_only in (False, True):  # alone too, because a conftest.py can leave the file out of the whole suite
        grade = grade_code(suite, task, solved, runner, hidden_only=hidden_only)
        if not grade.passed:
            tests = "the hidden tests" if hidden_only else "the hidden tests or the project's own"
            return f"the reference solution fails {tests}: {grade.detail}\n{grade.output}"
    ws = Workspace(solved)
    formatted = CommandCheck("ruff format", ["ruff", "format", "--diff", "."], ws, runner)
    results = [check.run() for check in [*standard_checks(["ruff", "mypy", "imports"], ws, runner), formatted]]
    return "\n".join(f"the reference solution fails {r.name}: {r.report}" for r in results if not r.ok)


def grade_research(suite: Suite, task: TaskSpec, answer: str, fetch: PageCache | None = None) -> Grade:
    cache = fetch or PageCache()
    if fetch is None:
        tools = {t.name: t for t in web_tools(cache)}
        for _, url in SOURCE_LINE.findall(answer):
            tools["fetch_page"].invoke({"url": clean_url(url)})  # an unreachable source fails the check below
    cited = check_citations(answer, cache.texts())
    if not cited.ok:
        return Grade(False, f"citations: {cited.report.splitlines()[0]}")
    groups = suite.research_grader(task.id).facts
    text = answer.lower()
    missing = [g[0] for g in groups if not any(phrase in text for phrase in g)]
    return Grade(not missing, f"missing facts: {', '.join(missing)}" if missing else "all facts present")


def load_suite(path: Path) -> Suite:
    if not (path / "tasks").is_dir() or not (path / "workspace").is_dir():
        raise ValueError(f"{path} is not a task suite (needs tasks/ and workspace/)")
    return Suite(path)


__all__ = [
    "Grade",
    "Suite",
    "apply_edits",
    "broken_rule",
    "fresh_copy",
    "grade_code",
    "grade_research",
    "load_suite",
    "load_task",
]
