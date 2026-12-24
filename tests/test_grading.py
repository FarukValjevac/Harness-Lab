import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from harness.grading import HIDDEN_TEST, apply_edits, fresh_copy, grade_code, grade_research, load_suite
from harness.tools.shell import LocalRunner, Outcome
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


class Passing:
    """A runner that reports success, after an optional change to the workspace."""

    def __init__(self, change: Callable[[], object] = lambda: None) -> None:
        self.change = change

    def run(self, argv: list[str], cwd: Path, timeout: float) -> Outcome:
        assert (cwd / HIDDEN_TEST).read_text() == SUITE.grader(CODE_TASKS[0].id, ".py").read_text()
        self.change()
        return Outcome(0, "1 passed")


@pytest.fixture
def linked(tmp_path: Path) -> tuple[Path, Path]:
    """A workspace, and a folder outside it that has a file with the hidden test's name."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / Path(HIDDEN_TEST).name).write_text("kept")
    return fresh_copy(SUITE, tmp_path / "ws"), outside / Path(HIDDEN_TEST).name


def test_hidden_test_replaces_a_link_at_its_path(linked: tuple[Path, Path]) -> None:
    ws, outside = linked
    (ws / HIDDEN_TEST).symlink_to(outside)
    assert grade_code(SUITE, CODE_TASKS[0], ws, Passing()).passed
    assert outside.read_text() == "kept" and not (ws / HIDDEN_TEST).is_symlink()


@pytest.mark.parametrize("during", [False, True], ids=["before the run", "during the run"])
def test_a_linked_tests_folder_is_a_failed_grade(linked: tuple[Path, Path], during: bool) -> None:
    ws, outside = linked

    def link_tests() -> None:
        (ws / "tests").rename(ws / "moved")
        (ws / "tests").symlink_to(outside.parent)

    if not during:
        link_tests()
    grade = grade_code(SUITE, CODE_TASKS[0], ws, Passing(link_tests) if during else Passing())
    assert not grade.passed and "tests is a link" in grade.detail
    assert outside.read_text() == "kept"


def test_a_workspace_without_room_for_the_hidden_test_is_a_failed_grade(tmp_path: Path) -> None:
    ws = fresh_copy(SUITE, tmp_path / "ws")
    (ws / HIDDEN_TEST).mkdir()
    assert "hidden test could not run" in grade_code(SUITE, CODE_TASKS[0], ws, Passing()).detail
    shutil.rmtree(ws / "tests")
    assert "hidden test could not run" in grade_code(SUITE, CODE_TASKS[0], ws, Passing()).detail
