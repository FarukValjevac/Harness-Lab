import hashlib
import re
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from harness.grading import (
    HIDDEN_TEST,
    Grade,
    Suite,
    apply_edits,
    broken_rule,
    clear_hidden_test,
    fresh_copy,
    grade_code,
    grade_research,
    load_suite,
)
from harness.parts.citations import SOURCE_LINE
from harness.repo import git
from harness.task import TaskSpec
from harness.tools.shell import LocalRunner, Outcome
from harness.tools.web import Page, PageCache

EASY = Path(__file__).parent.parent / "practice/easy"
SUITE = load_suite(EASY)
HARD = Suite(EASY.parent / "hard")
CODE_TASKS = [t for t in SUITE.tasks() if t.kind == "code"]
RESEARCH_TASKS = [t for t in HARD.tasks() if t.kind == "research"]


def test_suite_size() -> None:
    kinds = [t.kind for t in SUITE.tasks()]
    assert kinds.count("code") >= 8 and kinds.count("research") >= 3


def easy_changes(easy: Path) -> dict[str, str]:
    """What differs from v1's files, whose checksums are in easy.sha256. Files that git ignores do not count."""
    lines = (Path(__file__).parent / "easy.sha256").read_text().splitlines()
    frozen = {name: digest for digest, name in (line.split("  ", 1) for line in lines)}
    listed = git(easy, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    assert listed.returncode == 0, listed.stderr
    paths = {name: easy / name for name in listed.stdout.split("\0") if name}
    found = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in paths.items() if path.is_file()}
    found |= {name: f"link to {path.readlink()}" for name, path in paths.items() if path.is_symlink()}
    return {
        name: "added" if name not in frozen else "removed" if name not in found else "changed"
        for name in sorted(frozen.keys() | found.keys())
        if frozen.get(name) != found.get(name)
    }


def test_the_easy_tasks_are_v1s_byte_for_byte() -> None:
    changes = easy_changes(EASY)
    assert not changes, (
        f"practice/easy is frozen, but these files are not v1's: {changes}. v2 is compared with v1's results on "
        "exactly these tasks, so any edit, even a better test or a typo, makes the results incomparable. Undo it, "
        "and do not update easy.sha256. New tasks belong in the hard tier."
    )


def test_any_edit_of_the_easy_tasks_is_noticed(tmp_path: Path) -> None:
    easy = tmp_path / "easy"
    shutil.copytree(EASY, easy, ignore=shutil.ignore_patterns("__pycache__", ".*"))
    assert git(easy, "init", "--quiet").returncode == 0
    assert easy_changes(easy) == {}
    (easy / "tasks/roman.toml").write_bytes((EASY / "tasks/roman.toml").read_bytes().replace(b"\n", b"\r\n"))
    (easy / "graders/chunk.py").unlink()
    (easy / "tasks/new.toml").touch()
    (easy / "workspace/hard").symlink_to(EASY.parent / "hard/workspace")
    (easy / "graders/roman.py").unlink()
    (easy / "graders/roman.py").symlink_to(EASY / "graders/roman.py")
    assert easy_changes(easy) == {
        "graders/chunk.py": "removed",
        "graders/roman.py": "changed",
        "tasks/new.toml": "added",
        "tasks/roman.toml": "changed",
        "workspace/hard": "added",
    }


def test_git_never_converts_the_line_endings_of_the_easy_tasks() -> None:
    assert git(EASY, "check-attr", "text", "tasks/roman.toml").stdout == "tasks/roman.toml: text: unset\n"


def test_untouched_workspace_is_green_and_never_leaks_graders(tmp_path: Path) -> None:
    ws = fresh_copy(SUITE, tmp_path / "ws")
    assert LocalRunner().run(["pytest", "-q"], ws, 120).exit_code == 0
    assert not list(ws.rglob("*hidden*"))


@pytest.mark.parametrize("task", CODE_TASKS, ids=lambda t: t.id)
def test_reference_solution_passes_and_untouched_workspace_fails(task: object, tmp_path: Path) -> None:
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


@pytest.fixture
def job(tmp_path: Path) -> tuple[Suite, TaskSpec]:
    """A job of two features. The project's own test fails once the file `broken` is there."""
    suite = Suite(tmp_path / "suite")
    hidden = "from pathlib import Path\n\n\ndef test_it() -> None:\n    assert Path('{}.txt').exists()\n"
    files = {
        "workspace/tests/test_own.py": hidden.replace("exists()", "exists() is False").format("broken"),
        "graders/job.one.py": hidden.format("one"),
        "graders/job.two.py": hidden.format("two"),
        "solutions/job.toml": '[[edit]]\nfile = "one.txt"\nnew = "1"\n[[edit]]\nfile = "two.txt"\nnew = "2"\n',
    }
    for name, text in files.items():
        (suite.root / name).parent.mkdir(parents=True, exist_ok=True)
        (suite.root / name).write_text(text)
    features = [TaskSpec(id=name, goal="Write the file", acceptance=["it exists"]) for name in ("one", "two")]
    return suite, TaskSpec(id="job", goal="Write two files", acceptance=["both exist"], features=features)


def test_a_job_passes_when_the_hidden_tests_of_every_feature_do(job: tuple[Suite, TaskSpec], tmp_path: Path) -> None:
    suite, task = job
    ws = fresh_copy(suite, tmp_path / "ws", task)
    (ws / "two.txt").touch()
    grade = grade_code(suite, task, ws, LocalRunner())
    assert not grade.passed and grade.detail.startswith("1 of 2 features fail: one: 1 failed")
    assert "one.txt" in grade.output
    (ws / "one.txt").touch()
    assert grade_code(suite, task, ws, LocalRunner()).passed
    (ws / "broken.txt").touch()
    assert not grade_code(suite, task, ws, LocalRunner()).passed


def test_hidden_tests_of_the_same_size_and_second_are_told_apart(job: tuple[Suite, TaskSpec], tmp_path: Path) -> None:
    suite, _ = job
    ws = fresh_copy(suite, tmp_path / "ws")
    old = ws / "tests/__pycache__/test_zz_hidden_grader.cpython-312-pytest-9.0.0.pyc"
    old.parent.mkdir(parents=True, exist_ok=True)
    old.touch()
    clear_hidden_test(ws)
    assert not old.exists()


def test_every_feature_of_a_job_needs_hidden_tests_that_can_fail(job: tuple[Suite, TaskSpec], tmp_path: Path) -> None:
    suite, task = job
    suite.grader("job", ".two.py").write_text("def test_it() -> None:\n    pass\n")
    found = broken_rule(suite, task, LocalRunner(), tmp_path / "scratch")
    assert found == "the hidden tests pass without the solution: two"


@pytest.mark.parametrize("task", [t for t in HARD.tasks() if t.kind == "code"], ids=lambda t: t.id)
def test_every_hard_code_task_keeps_the_rule(task: TaskSpec, tmp_path: Path) -> None:
    assert broken_rule(HARD, task, LocalRunner(), tmp_path) == ""


@pytest.mark.parametrize("task", [t for t in HARD.tasks() if HARD.setup(t.id).exists()], ids=lambda t: t.id)
def test_only_the_tests_that_a_hard_task_names_fail_at_its_start(task: TaskSpec, tmp_path: Path) -> None:
    untouched = fresh_copy(HARD, tmp_path / "untouched", task)
    output = LocalRunner().run(["pytest", "-q", "-rfE", "--tb=no", "-p", "no:cacheprovider"], untouched, 300).output
    failed = re.findall(r"^(?:FAILED|ERROR) \S+?::(\w+)", output, re.MULTILINE)
    assert " passed" in output and sorted(set(failed)) == sorted(re.findall(r"`(test_\w+)`", task.goal)), output


# the right document is read from the reference: this file is no place for the answers of held-out tasks
FIXED_LINE = re.compile(r"^Holds today: RFC (\d+) \[(\d+)\]$", re.MULTILINE)
FIXED_LINE_TASKS = [t for t in RESEARCH_TASKS if FIXED_LINE.search(HARD.research_grader(t.id).reference)]


def cited_pages(task: TaskSpec) -> PageCache:
    """The sources of the reference answer, each with the answer as its text: no test uses the network, and the
    sources themselves are read when a model is graded."""
    reference = HARD.research_grader(task.id).reference
    pages = PageCache()
    for _, url in SOURCE_LINE.findall(reference):
        pages.add(Page(url, "", reference))
    return pages


@pytest.mark.parametrize("task", RESEARCH_TASKS, ids=lambda t: t.id)
def test_every_hard_research_task_has_a_right_answer(task: TaskSpec) -> None:
    pages = cited_pages(task)
    assert len(pages.texts()) > 1
    assert grade_research(HARD, task, HARD.research_grader(task.id).reference, pages).detail == "all facts present"


@pytest.mark.parametrize(
    "line",
    [
        "Holds today: RFC {} [{}]",
        "holds today: rfc {} [{}]",
        "**Holds today: RFC {} [{}]**",
        "**Holds today:** RFC {} [{}]",
        "**Holds today**: RFC {} [{}]",
        "Holds today: **RFC {}** [{}]",
        "**Holds today:** **RFC {}** [{}]",
        "**Holds today**: **RFC {}** [{}]",
    ],
)
@pytest.mark.parametrize("task", FIXED_LINE_TASKS, ids=lambda t: t.id)
def test_an_answer_passes_only_with_the_document_that_holds(task: TaskSpec, line: str) -> None:
    reference = HARD.research_grader(task.id).reference
    [fixed_line] = FIXED_LINE.finditer(reference)
    right, source = fixed_line.groups()
    others = set(re.findall(r"RFC (\d+)", reference)) - {right}
    assert others

    def grade(document: str) -> Grade:
        answer = reference.replace(fixed_line[0], line.format(document, source))
        return grade_research(HARD, task, answer, cited_pages(task))

    assert grade(right).passed
    for wrong in others:
        assert grade(wrong).detail == f"missing facts: holds today: rfc {right}"


def test_every_hard_task_is_in_one_split_and_held_out_answers_are_apart() -> None:
    splits = HARD.splits()
    held_out = set(splits["held-out"])
    assert sorted([*splits["eval"], *splits["held-out"]]) == sorted(task.id for task in HARD.tasks())
    assert set(splits["tiny"]) <= set(splits["eval"])
    for folder in ("graders", "solutions", "setups"):
        assert {path.name.split(".")[0] for path in (HARD.root / folder).glob("*")} <= set(splits["eval"])
        assert {path.name.split(".")[0] for path in (HARD.root / "held-out" / folder).glob("*")} <= held_out
