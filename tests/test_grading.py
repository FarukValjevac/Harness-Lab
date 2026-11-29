from pathlib import Path

import pytest

from harness.grading import apply_edits, fresh_copy, grade_code, grade_research, load_suite
from harness.tools.shell import LocalRunner
from harness.tools.web import Page, PageCache

SUITE = load_suite(Path(__file__).parent.parent / "practice")
CODE_TASKS = [t for t in SUITE.tasks() if t.kind == "code"]


def test_suite_size() -> None:
    kinds = [t.kind for t in SUITE.tasks()]
    assert kinds.count("code") >= 8 and kinds.count("research") >= 3


def test_untouched_workspace_is_green_and_never_leaks_graders(tmp_path: Path) -> None:
    ws = fresh_copy(SUITE, tmp_path / "ws")
    assert LocalRunner().run(["pytest", "-q"], ws, 120).exit_code == 0
    assert not list(ws.rglob("*hidden*"))


@pytest.mark.parametrize("task", CODE_TASKS, ids=lambda t: t.id)
def test_reference_solution_passes_and_untouched_workspace_fails(task: object, tmp_path: Path) -> None:
    from harness.guides import TaskSpec

    assert isinstance(task, TaskSpec)
    untouched = fresh_copy(SUITE, tmp_path / "untouched")
    assert not grade_code(SUITE, task, untouched, LocalRunner()).passed
    solved = fresh_copy(SUITE, tmp_path / "solved")
    apply_edits(solved, SUITE.solution(task.id))
    grade = grade_code(SUITE, task, solved, LocalRunner())
    assert grade.passed, grade.detail
    for tool in (["ruff", "check", "."], ["mypy", "."]):
        outcome = LocalRunner().run(tool, solved, 120)
        assert outcome.exit_code == 0, outcome.output


def test_research_grading() -> None:
    task = next(t for t in SUITE.tasks() if t.id == "research-python")
    url = "https://en.wikipedia.org/wiki/Python_(programming_language)"
    cache = PageCache()
    cache.add(Page(url, "Python", "Python was created by Guido van Rossum and first released in 1991."))
    good = f"Python was first released in 1991 by Guido van Rossum [1].\n\nSources:\n[1] {url}"
    assert grade_research(SUITE, task, good, cache).passed
    assert grade_research(SUITE, task, good.replace("1991", "the nineties"), cache).detail == "missing facts: 1991"
    assert not grade_research(SUITE, task, "Python is from 1991 by van Rossum.", cache).passed
