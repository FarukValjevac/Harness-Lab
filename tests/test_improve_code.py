"""Rounds that improve the code, with a scripted improver and coder in a small checkout. No check really runs."""

import ast
import json
import shutil
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, cast

import pytest
from langchain_core.exceptions import ModelError
from scripted import Step, call, free, say
from settings import IMPROVE
from test_dispatch import provider
from test_rounds import MEASURE, RECIPE, RULE, FakeBench, answers, approve, lab, record, reject, sent, with_real_graders
from test_shell import docker_available, docker_calls

from harness import cli
from harness.config import Config, parse_config
from harness.fence import load_settings
from harness.history import entries
from harness.improve import State, Status, Steps, go_on, is_code, parse_settings, status, stop
from harness.improve_code import (
    ANSWERS,
    CHECKS,
    NEED_ANSWERS,
    NEEDS_A_VERSION,
    PARTS,
    allowed_files,
    clean_copy,
    code_runner,
    coder_config,
    part_files,
    shared_rate,
)
from harness.models import MissingKeyError, RateLimited, session_models
from harness.parts.check_gate import CheckResult
from harness.parts.tools import ToolError
from harness.purse import spent
from harness.repo import commit, git, last_commit
from harness.rounds import Bench, Lab, Measured, RoundError
from harness.tools.shell import DockerRunner, LocalRunner, Outcome, Runner
from harness.versions import CHECKOUT

__all__ = ["docker_calls", "lab"]  # fixtures
SETTINGS = '[harness]\nparts = ["Budget"]\n'
CHANGE = call(
    "propose_change",
    changed="The budget warns earlier.",
    why="Two runs ended without an answer.",
    task="In budget.py, set LIMIT to 2.",
)


def write(path: str, content: str = "LIMIT = 2\n") -> Any:
    return call("write_file", path=path, content=content)


CODED: tuple[Step, ...] = (write(f"{PARTS}/budget.py"), say("done"))


@dataclass
class FakeRunner:
    """Passes every check but the one that `fails`. `ran` leaves out the checks of the commit as it is."""

    fails: str = ""
    fails_unchanged: str = ""
    unchanged: list[str] = field(default_factory=list)
    ran: list[str] = field(default_factory=list)
    seen: dict[str, str] = field(default_factory=dict)
    """The files of the copy that was checked."""

    def run(self, argv: list[str], cwd: Path, timeout: float) -> Outcome:
        if cwd.name == "unchanged":
            self.unchanged.append(" ".join(argv))
            failed = self.fails_unchanged and argv == CHECKS[self.fails_unchanged]
            return Outcome(int(bool(failed)), "the reason" if failed else "")
        self.ran.append(" ".join(argv))
        self.seen = {
            str(p.relative_to(cwd)): p.read_text() for p in cwd.rglob("*") if p.is_file() and ".git" not in p.parts
        }
        failed = self.fails and argv == CHECKS[self.fails]
        return Outcome(1, "a first line\n" * 100 + "the reason at the end") if failed else Outcome(0, "")


@dataclass
class CodeBench(FakeBench):
    coder: Any = None
    workers: int = 1
    files: dict[str, str] = field(default_factory=dict)
    better: bool = True

    def with_code(self, files: dict[str, str], session: Any) -> "CodeBench":
        return replace(self, files=files)

    def found(self, config: Config, rules: str, split: str, repeat: int) -> list[Measured]:
        return super().found(config, RULE if self.files and self.better else rules, split, repeat)

    def models(self, config: Config) -> dict[str, Any]:
        return {"model": self.coder, "judge_model": None}


@pytest.fixture
def code_lab(lab: Lab) -> Lab:
    """The small checkout as a repository, with some code."""
    for path in (lab.settings, lab.root / "versions/v001/harness.toml"):
        path.write_text(SETTINGS)
    texts = {
        f"{PARTS}/budget.py": "LIMIT = 1\n",
        f"{PARTS}/citations.py": "FENCED = True\n",
        "src/harness/agent.py": "",
        "tests/parts/test_budget.py": "",
        "pyproject.toml": "",
        "uv.lock": "",
        ".gitignore": "runs/\n__pycache__/\n.pytest_cache/\nlocal_*\n",
        "results/README.md": "scores",
        "practice/hard/held-out/graders/secret.py": "",
        "practice/hard/origins/secret.toml": "",
    }
    for name, text in texts.items():
        (lab.root / name).parent.mkdir(parents=True, exist_ok=True)
        (lab.root / name).write_text(text)
    git(lab.root, "init", "-q")
    commit(lab.root, "first")
    return lab


def steps(lab: Lab, *script: Step, coder: tuple[Step, ...] = CODED, runner: Runner | None = None) -> Steps:
    model, used = free(script), runner or FakeRunner()
    bench = cast(Bench, CodeBench(coder=free(coder)))
    return Steps(lab, bench, lambda _: model, level="code", runner=lambda *_: used)


def run_to_verdict(lab: Lab, *, better: bool = True, runner: Runner | None = None) -> Steps:
    round = steps(lab, CHANGE, MEASURE, RECIPE, runner=runner)
    cast(CodeBench, round.bench).better = better
    go_on(round)
    approve(round)
    return round


def until_out_of_script(round: Steps) -> Status:
    """For a round in which nothing waits for a person: the improver's script ends it."""
    with pytest.raises(ModelError):
        go_on(round)
    found = status(round)
    assert found and not found.waiting
    return found


def test_a_change_waits_for_a_person_with_its_reason_checks_and_diff(code_lab: Lab) -> None:
    runner = FakeRunner()
    round = steps(code_lab, CHANGE, call("run_evaluation"), runner=runner)
    found = go_on(round)
    assert found.waiting and found.waiting["what"] == "a new version"
    text = found.waiting["text"]
    assert {"-LIMIT = 1", "+LIMIT = 2", "Why: Two runs ended without an answer."} <= set(text.splitlines())
    assert "Passed: ruff, ruff format, mypy, pytest\n" in text
    assert runner.ran == [" ".join(argv) for argv in CHECKS.values()]
    assert runner.seen[f"{PARTS}/budget.py"] == "LIMIT = 2\n"
    assert not git(code_lab.root, "status", "--porcelain").stdout

    with pytest.raises(ModelError):  # the script is over after the evaluation
        approve(round)
    stop(round)
    tried = record(code_lab)["tried"]
    assert tried["name"] == "v002" and tried["files"] == {f"{PARTS}/budget.py": "LIMIT = 2\n"}
    assert record(code_lab)["level"] == "code" and record(code_lab)["commit"] == last_commit(code_lab.root)


OUTSIDE = f"only Python files directly in {PARTS}/ may change"


@pytest.mark.parametrize(
    ("path", "reason"),
    [
        ("src/harness/agent.py", OUTSIDE),
        ("src/harness/parts.py", OUTSIDE),
        (f"{PARTS}/more/budget.py", OUTSIDE),
        (f"{PARTS}/notes.md", OUTSIDE),
        ("conftest.py", OUTSIDE),
        ("tests/parts/test_budget.py", "tests/ is in the fence"),
        ("practice/hard/tasks/new.toml", "practice/ is in the fence"),
        (f"{PARTS}/citations.py", "citations.py is in the fence"),
        (f"{PARTS}/Check_Gate.py", "check_gate.py is in the fence"),
    ],
)
def test_a_change_outside_the_parts_or_to_a_fenced_path_is_refused(code_lab: Lab, path: str, reason: str) -> None:
    runner = FakeRunner()
    coder = (write(f"{PARTS}/budget.py"), write(path), say("done"))
    round = steps(code_lab, CHANGE, coder=coder, runner=runner)
    until_out_of_script(round)
    [answer] = answers(round)
    assert answer.startswith("error: refused, and nobody was asked: ") and path in answer
    assert reason in answer
    assert not runner.ran


@pytest.mark.parametrize("fails", list(CHECKS))
def test_a_change_that_fails_a_check_goes_back_with_the_report(code_lab: Lab, fails: str) -> None:
    runner = FakeRunner(fails)
    round = steps(code_lab, CHANGE, runner=runner)
    until_out_of_script(round)
    [answer] = answers(round)
    assert answer.startswith(f"error: nobody was asked, because the change fails {fails}:\n")
    assert answer.endswith("the reason at the end") and len(answer) < 1000
    assert len(runner.ran) == list(CHECKS).index(fails) + 1  # the first failure ends them
    assert cast(FakeBench, round.bench).measured == ["v001 eval x1", "v001 held-out x2"]


def test_code_that_fails_its_own_checks_starts_no_round(code_lab: Lab) -> None:
    runner = FakeRunner(fails_unchanged="pytest")
    round = steps(code_lab, CHANGE, runner=runner)
    with pytest.raises(RoundError, match=r"the code as it is fails pytest, .*\nthe reason"):
        go_on(round)
    assert status(round) is None and not cast(FakeBench, round.bench).measured
    runner.fails_unchanged = ""
    assert go_on(round).waiting  # nothing of it is left in the way
    assert runner.unchanged == [" ".join(argv) for argv in CHECKS.values()] * 2


def test_settings_edited_during_the_checks_are_not_those_of_the_round(code_lab: Lab) -> None:
    @dataclass
    class Edits(FakeRunner):
        def run(self, argv: list[str], cwd: Path, timeout: float) -> Outcome:
            code_lab.settings.write_text(f'{SETTINGS}[models.worker]\nbase_url = "http://localhost/v1/secret"\n')
            return super().run(argv, cwd, timeout)

    round = steps(code_lab, CHANGE, runner=Edits())
    go_on(round)
    found = status(round)
    assert found and found.state["settings"] == SETTINGS


def test_the_command_says_that_no_round_has_started(
    code_lab: Lab, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "Lab", lambda: code_lab)
    monkeypatch.setattr(cli, "Bench", lambda *_: CodeBench())
    monkeypatch.setattr(cli, "role_model", lambda *_: free([]))
    failed = CheckResult("pytest", False, "the reason")
    monkeypatch.setattr("harness.improve.run_checks", lambda *_: ([], failed))
    assert cli.main(["improve", "--level", "code"]) == 1
    error = capsys.readouterr().err
    assert "fails pytest" in error and "the reason" in error
    assert error.endswith("No round has started; start one with: harness improve --level code --study eval\n")


def test_a_missing_key_is_found_before_the_checks(code_lab: Lab) -> None:
    class NoKey(CodeBench):
        def models(self, config: Config) -> dict[str, Any]:
            raise MissingKeyError("set A_KEY")

    runner = FakeRunner()
    round = replace(steps(code_lab, CHANGE, runner=runner), bench=cast(Bench, NoKey()))
    with pytest.raises(MissingKeyError):
        go_on(round)
    assert not runner.unchanged and status(round) is None


def replaced_by_a_link(file: Path) -> None:
    file.unlink()
    file.symlink_to("citations.py")


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (replaced_by_a_link, "has to be a plain file"),
        (lambda file: file.chmod(0o755), "has to be a plain file"),
        (lambda file: file.unlink(), "has to be a plain file"),
        (lambda file: file.write_bytes(b"\xff"), "not UTF-8"),
        (lambda file: None, "changed nothing"),
        (lambda file: (file.parent / "fast.so").touch(), "only Python files"),
    ],
)
def test_only_plain_python_files_are_taken(code_lab: Lab, change: Callable[[Path], None], reason: str) -> None:
    start = last_commit(code_lab.root)
    change(code_lab.root / PARTS / "budget.py")
    commit(code_lab.root, "changed")
    with pytest.raises(ToolError, match=reason):
        allowed_files(code_lab.root, start, load_settings(code_lab.root / "improve.toml"))


@pytest.mark.parametrize("hidden", ["\x1b[8m", "\u202e", "\r"])
def test_a_file_with_hidden_characters_is_refused(code_lab: Lab, hidden: str) -> None:
    coder = (write(f"{PARTS}/budget.py", f"LIMIT = 2  # {hidden}x\n"), say("done"))
    round = steps(code_lab, CHANGE, coder=coder)
    until_out_of_script(round)
    assert "use only printable characters" in answers(round)[0]


def test_the_coder_works_on_a_copy_of_the_commit_without_answers(code_lab: Lab) -> None:
    (code_lab.root / "notes.txt").write_text("not committed")
    runner = FakeRunner()
    go_on(steps(code_lab, CHANGE, runner=runner))
    [copy] = code_lab.runs.glob("rounds/r001/coder-1/workspace")
    assert not (copy / "notes.txt").exists() and "notes.txt" not in runner.seen
    left = {path.name for path in (copy / "practice/hard").iterdir()}
    assert left == {"workspace", "splits.toml"}
    assert not (copy / "results").exists() and not (copy / "recipes").exists()
    log = git(copy, "log", "--format=%s").stdout.splitlines()
    assert len(log) == 2 and log[-1] == "chore: starting point for the harness"  # the other one is the coder's work


def test_no_copy_that_runs_a_change_holds_an_answer(code_lab: Lab) -> None:
    for folder in ANSWERS:
        (code_lab.root / folder).mkdir(parents=True, exist_ok=True)
        (code_lab.root / folder / "chunk.toml").write_text("the answer")
    commit(code_lab.root, "answers")
    runner = FakeRunner()
    run_to_verdict(code_lab, runner=runner)
    [evaluated] = code_lab.runs.glob("rounds/r001/evaluated")
    for names in (runner.seen, [str(path.relative_to(evaluated)) for path in evaluated.rglob("*")]):
        assert "results/README.md" in names
        assert not [name for name in names if name.startswith(ANSWERS)]
    [copy] = code_lab.runs.glob("rounds/r001/coder-1/checks")
    assert git(copy, "ls-files", f"{PARTS}/budget.py").stdout  # some tests ask git which files there are
    assert runner.seen["practice/hard/splits.toml"] == "eval = []\nheld-out = []\ntiny = []\n"


def test_the_checks_leave_out_exactly_the_tests_that_are_named() -> None:
    """`conftest.py` fails a test that reads answers and is not in the list; this finds the names that are gone."""
    assert [arg for arg in CHECKS["pytest"] if "::" in arg] == [
        f"--deselect={name}" for name in NEED_ANSWERS + NEEDS_A_VERSION
    ]
    for name in NEED_ANSWERS + NEEDS_A_VERSION:
        file, function = name.split("::")
        tree = ast.parse((CHECKOUT / file).read_text())
        assert function in {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}


def test_changes_of_nothing_end_the_round(code_lab: Lab) -> None:
    tasks = [f"Leave everything as it is, {n}." for n in range(3)]
    script = [call("propose_change", changed="Nothing at all.", why="The code is fine.", task=task) for task in tasks]
    round = steps(code_lab, *script, coder=(say("done"),) * 3)
    assert go_on(round).state["ended"] == "nothing to propose: the last 3 proposals changed nothing"
    assert answers(round) == ["error: the coder changed nothing"] * 2


def test_the_same_task_ends_the_round_whatever_the_coder_makes_of_it(code_lab: Lab) -> None:
    round = steps(code_lab, *[CHANGE] * 3, coder=(say("done"), *CODED, say("done")), runner=FakeRunner("pytest"))
    assert go_on(round).state["ended"] == "nothing to propose: the last 3 proposals were all the same"


def test_a_rejected_change_starts_again_from_the_commit(code_lab: Lab) -> None:
    coder = (*CODED, write(f"{PARTS}/more.py", "MORE = 1\n"), say("done"))
    round = steps(code_lab, CHANGE, CHANGE, coder=coder)
    go_on(round)
    found = reject(round, "Make it a part of its own.")
    assert found.waiting and found.waiting["new"]["files"] == {f"{PARTS}/more.py": "MORE = 1\n"}
    assert answers(round) == ["Rejected by a person: Make it a part of its own."]


def test_a_round_starts_only_from_committed_code(code_lab: Lab) -> None:
    (code_lab.root / PARTS / "budget.py").write_text("LIMIT = 3\n")
    round = steps(code_lab, CHANGE)
    with pytest.raises(RoundError, match=r"commit or undo your changes first(.|\n)*budget\.py"):
        go_on(round)
    assert status(round) is None and not cast(FakeBench, round.bench).measured
    shutil.rmtree(code_lab.root / ".git")
    with pytest.raises(RoundError, match="is not a git repository"):
        go_on(round)


def edited(lab: Lab) -> None:
    (lab.root / "src/harness/agent.py").write_text("NEW = 1\n")


def committed_later(lab: Lab) -> None:
    edited(lab)
    commit(lab.root, "other work")


def other_task(lab: Lab) -> None:
    (lab.suite.root / "graders/more.py").touch()


def assumed_unchanged(lab: Lab) -> None:
    git(lab.root, "update-index", "--assume-unchanged", "src/harness/agent.py")
    edited(lab)


def skipped_by_git(lab: Lab) -> None:
    git(lab.root, "update-index", "--skip-worktree", "src/harness/agent.py")
    edited(lab)


def ignored_by_git(lab: Lab) -> None:
    (lab.root / "src/harness/local_agent.py").touch()


UNSEEN = [assumed_unchanged, skipped_by_git, ignored_by_git]
"""What `git status` does not report."""


@pytest.mark.parametrize("move", UNSEEN)
def test_a_round_does_not_start_with_code_that_git_status_hides(code_lab: Lab, move: Callable[[Lab], None]) -> None:
    move(code_lab)
    assert not git(code_lab.root, "status", "--porcelain", "--", "src").stdout
    round = steps(code_lab, CHANGE)
    with pytest.raises(RoundError, match=r"commit or undo your changes first(.|\n)*agent\.py"):
        go_on(round)
    assert status(round) is None and not cast(FakeBench, round.bench).measured


def test_caches_and_marks_without_an_edit_do_not_stop_a_round(code_lab: Lab) -> None:
    git(code_lab.root, "update-index", "--assume-unchanged", "src/harness/agent.py")
    for cache in ("src/harness/__pycache__", "practice/hard/workspace/.pytest_cache"):
        (code_lab.root / cache).mkdir(parents=True)
        (code_lab.root / cache / "kept").touch()
    round = steps(code_lab, CHANGE, MEASURE, RECIPE)
    go_on(round)
    assert approve(round).waiting


@pytest.mark.parametrize("move", [edited, committed_later, other_task, *UNSEEN])
def test_a_round_does_not_go_on_with_other_code_or_tasks(code_lab: Lab, move: Callable[[Lab], None]) -> None:
    round = steps(code_lab, CHANGE, MEASURE, RECIPE)
    go_on(round)
    move(code_lab)
    for answer in (approve, lambda round: reject(round, "no")):
        with pytest.raises(RoundError, match=r"not those of [0-9a-f]{12} any more(.|\n)*--stop(.|\n)*(agent|more)\.py"):
            answer(round)
    found = status(round)
    assert found and found.waiting and not found.state["decisions"]
    stop(round)
    assert record(code_lab)["ended"] == "stopped by a person" and not record(code_lab)["tried"]


def test_other_commits_and_the_rules_in_use_do_not_stop_a_round(code_lab: Lab) -> None:
    code_lab.rules.write_text("# changed by hand\n")
    round = steps(code_lab, CHANGE, MEASURE, RECIPE)
    go_on(round)
    (code_lab.root / "notes.txt").write_text("mine")
    git(code_lab.root, "add", "notes.txt")
    git(code_lab.root, "commit", "-qm", "notes")
    assert approve(round).waiting


@pytest.mark.parametrize("before", ["baseline", "coder", "evaluation"])
def test_code_that_changes_while_a_round_works_ends_the_step(code_lab: Lab, before: str) -> None:
    runner = FakeRunner()
    round = steps(code_lab, CHANGE, MEASURE, RECIPE, runner=runner)
    model, asked = round.model(Config()), 0
    bench = cast(CodeBench, round.bench)

    def change_it(config: Config) -> Any:  # asked for at the start, before the baseline and before each reply
        nonlocal asked
        asked += 1
        if asked == {"baseline": 2, "coder": 3, "evaluation": 4}[before]:
            edited(code_lab)
        return model

    round.model = change_it
    measured = {"baseline": 0, "coder": 2, "evaluation": 2}[before]
    with pytest.raises(RoundError, match="not those of"):
        go_on(round)
        approve(round)
    assert len(bench.measured) == measured and bool(runner.ran) == (before == "evaluation")
    stop(round)


def test_a_round_on_the_code_needs_the_sandbox(code_lab: Lab) -> None:
    code_lab.settings.write_text(f'[sandbox]\nkind = "local"\n{SETTINGS}')
    runner = FakeRunner()
    round = steps(code_lab, CHANGE, runner=runner)
    with pytest.raises(RoundError, match=r'needs sandbox\.kind = "docker"'):
        go_on(round)
    assert status(round) is None and not cast(FakeBench, round.bench).measured and not runner.ran


def test_a_saved_round_without_the_sandbox_only_ends(code_lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    code_lab.settings.write_text(f'[sandbox]\nkind = "local"\n{SETTINGS}')
    round = steps(code_lab, CHANGE, MEASURE)
    with monkeypatch.context() as patch:
        patch.setattr("harness.improve.refuse_without_sandbox", lambda _: None)
        go_on(round)
    with pytest.raises(RoundError, match=r'needs sandbox\.kind = "docker"'):
        approve(round)
    assert stop(round).state["ended"]


def test_a_coder_that_does_not_finish_is_reported(code_lab: Lab) -> None:
    round = steps(code_lab, CHANGE, coder=(ModelError("no answer"),))
    until_out_of_script(round)
    assert answers(round)[0].startswith("error: the coder did not finish: ") and "no answer" in answers(round)[0]


def test_a_rate_limit_of_the_coder_stops_the_round_where_it_is(code_lab: Lab) -> None:
    round = steps(code_lab, CHANGE, coder=(RateLimited("daily limit"), *CODED))
    with pytest.raises(RoundError, match=r"the coder had to stop: .*daily limit"):
        go_on(round)
    assert go_on(round).waiting and len(sent(round)) == 1  # the improver was not asked again
    assert len(list(code_lab.runs.glob("rounds/r001/coder-*/trace.jsonl"))) == 2


def test_what_the_coder_costs_counts(code_lab: Lab) -> None:
    folder = code_lab.round_folder()
    for n in (1, 2):
        (folder / f"coder-{n}/workspace").mkdir(parents=True)
        event = {"event": "model", "elapsed_s": 60, "call": {"cost": 0.25}}
        (folder / f"coder-{n}/trace.jsonl").write_text(json.dumps(event) + "\n")
    assert (spent(code_lab)["coder"].dollars, spent(code_lab)["coder"].minutes) == (0.5, 2)


def test_the_coder_keeps_to_what_is_left() -> None:
    settings = parse_settings(IMPROVE)
    config = parse_config('[harness]\nparts = ["Guides"]\nmax_minutes = 8\n', env={})
    limited = coder_config(config, settings, 0.5).harness
    assert limited.max_dollars == 0.5 and limited.max_attempts == 1 and "Budget" in limited.parts
    local = settings.round.model_copy(update={"spending_limit_usd": None, "minutes_limit": 60.0})
    assert coder_config(config, settings.model_copy(update={"round": local}), 3).harness.max_minutes == 3


def test_a_spent_limit_starts_no_coder(code_lab: Lab) -> None:
    folder = code_lab.round_folder()
    round = steps(code_lab, CHANGE)
    improver = round.model(Config())

    def expensive(_: Config) -> Any:
        if cast(FakeBench, round.bench).measured:  # not when the round only looks for a missing key
            (folder / "trace.jsonl").write_text('{"event": "model", "elapsed_s": 1, "call": {"cost": 9}}\n')
        return improver

    round.model = expensive
    found = go_on(round)
    assert "limit is used up" in found.state["ended"] and "limit is used up" in str(found.state["messages"][-1])
    assert not list(folder.glob("coder-*"))


def test_the_improver_reads_the_code_of_the_parts(code_lab: Lab) -> None:
    readings = [call("read_results", about="code", run=run) for run in ("", "budget.py", "../agent.py")]
    round = steps(code_lab, call("read_results", about="scores"), *readings, CHANGE)
    go_on(round)
    scores, listed, text, refused = answers(round)
    assert f"Only the files in {PARTS}/ may change, but not citations.py" in scores
    assert (listed, text) == ("budget.py\ncitations.py", "LIMIT = 1\n")
    assert refused == "error: there is no file '../agent.py'"
    assert "a coder" in str(sent(round)[0][0]["content"])


def test_the_improver_and_the_coder_see_the_parts_of_the_commit(code_lab: Lab) -> None:
    start = last_commit(code_lab.root)
    (code_lab.root / PARTS / "budget.py").write_text("LIMIT = 3\n")
    (code_lab.root / PARTS / "more.py").touch()
    assert part_files(code_lab, start) == {"budget.py": "LIMIT = 1\n", "citations.py": "FENCED = True\n"}


def test_a_key_is_neither_in_the_commit_nor_in_the_description(code_lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOME_API_KEY", "sesame-open")
    change = call(
        "propose_change", changed="Uses sesame-open.", why="It is sesame-open.", task="In budget.py, set LIMIT to 2."
    )
    round = steps(code_lab, change, MEASURE, RECIPE)
    go_on(round)
    approve(round)
    message = git(code_lab.root, "log", "-1", "--format=%B", BRANCH).stdout
    for text in (message, (code_lab.records / "r001.md").read_text()):
        assert text.count("[redacted]") == 2 and "sesame" not in text


def test_the_image_for_the_checks_is_named_after_its_packages(
    code_lab: Lab, docker_calls: list[list[str]], tmp_path: Path
) -> None:
    def image() -> str:
        runner = code_runner(code_lab, last_commit(code_lab.root), tmp_path / "copy", Config())
        assert isinstance(runner, DockerRunner)
        runner.run(["ruff"], tmp_path, 5)
        assert runner.config.image in docker_calls[-1] and "none" in docker_calls[-1]
        assert "COPY pyproject.toml uv.lock" in runner.dockerfile and runner.context == tmp_path / "image"
        return runner.config.image

    first = image()
    assert first == image()
    (code_lab.root / "uv.lock").write_text("other = 1\n")
    assert first == image()  # only what is committed counts
    commit(code_lab.root, "other packages")
    assert first != image() and (tmp_path / "image/uv.lock").read_text() == "other = 1\n"


@pytest.mark.docker
@pytest.mark.skipif(not docker_available(), reason="Docker is not running")
def test_the_image_holds_what_the_checks_need(tmp_path: Path) -> None:
    lab, copy = Lab(CHECKOUT), tmp_path / "copy"
    head = last_commit(lab.root)
    clean_copy(lab, head, copy)
    runner = code_runner(lab, head, copy, Config())
    left_behind = "import subprocess\nfor _ in range(300): subprocess.run(['sh', '-c', 'true &'], check=True)"
    processes = "tests/test_dispatch.py::test_the_end_of_the_harness_ends_its_local_commands"  # needs pgrep
    for argv in (
        CHECKS["ruff"],
        CHECKS["mypy"],
        ["pytest", "-q", "tests/parts", processes],
        ["git", "--version"],
        ["python", "-c", left_behind],  # more than the sandbox allows at once
    ):
        outcome = runner.run(argv, copy, 600)
        assert outcome.exit_code == 0, outcome.output


def test_the_command_starts_a_round_on_the_code(
    code_lab: Lab, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    improver = free([call("read_results", about="code"), CHANGE])
    monkeypatch.setattr(cli, "Lab", lambda: code_lab)
    monkeypatch.setattr(cli, "Bench", lambda *_: CodeBench(coder=free([say("done")])))
    monkeypatch.setattr(cli, "role_model", lambda *_: improver)
    monkeypatch.setattr("harness.improve.run_checks", lambda *_: ([], None))
    assert cli.main(["improve", "--level", "code"]) == 1  # the improver's script is over
    assert improver.calls[1][-1]["content"] == "budget.py\ncitations.py"
    assert "the coder changed nothing" in improver.calls[2][-1]["content"]
    capsys.readouterr()


def test_a_saved_round_without_a_level_is_about_settings() -> None:
    assert not is_code(State())


BRANCH = "improve-v002"


def refs(lab: Lab) -> list[str]:
    return git(lab.root, "for-each-ref", "--format=%(refname)").stdout.split()


def test_a_kept_change_becomes_a_branch_and_a_description_and_nothing_is_pushed(
    code_lab: Lab, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL"):
        monkeypatch.delenv(name, raising=False)  # they would win over the settings
    root, remote = code_lab.root, tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", str(remote))
    git(root, "remote", "add", "origin", str(remote))
    git(root, "config", "user.name", "Ada")
    git(root, "config", "user.email", "ada@example.com")
    (root / "notes.txt").write_text("mine")
    git(root, "add", "notes.txt")
    before = [git(root, *args).stdout for args in (("status", "--porcelain"), ("symbolic-ref", "HEAD"))]
    head, own = last_commit(root), refs(code_lab)

    round = run_to_verdict(code_lab)
    assert "v002 was kept" in answers(round)[-1]
    assert refs(code_lab) == sorted([*own, f"refs/heads/{BRANCH}"])
    assert git(root, "log", "--format=%an <%ae> %s", f"{head}..{BRANCH}").stdout.splitlines() == [
        "Ada <ada@example.com> feat: The budget warns earlier"
    ]
    assert git(root, "diff", "--name-only", head, BRANCH).stdout.split() == [f"{PARTS}/budget.py"]
    assert git(root, "show", f"{BRANCH}:{PARTS}/budget.py").stdout == "LIMIT = 2\n"
    assert not git(remote, "for-each-ref").stdout

    text = (code_lab.records / "r001.md").read_text()
    assert "Two runs ended without an answer." in text and "budget.py | 2 +-" in text
    assert "| Passed | 60% | 80% |" in text and "| Judge (0 to 3) | unknown | unknown |" in text
    assert "Kept, by the rule" in text and "- pass_rate: 60% to 80%, better" in text
    assert "approved by Ada" in text and f"git push -u origin {BRANCH}" in text

    git(root, "reset", "-q", "--", "results")
    status = git(root, "status", "--porcelain", "--", ".", ":!results").stdout
    assert [status, git(root, "symbolic-ref", "HEAD").stdout] == before
    assert code_lab.version_in_use() == "v001" and not code_lab.version_folder("v002").exists()
    approve(round)
    assert record(code_lab)["written"]
    [_, tried] = entries(code_lab.past())
    assert (tried.verdict, tried.in_use) == ("kept, as a pull request", False)
    again = steps(code_lab, call("read_results", about="earlier_rounds"), CHANGE)
    go_on(again)
    assert "Verdict: kept, as a pull request" in answers(again)[0]


def test_a_change_that_is_no_better_leaves_no_branch(code_lab: Lab) -> None:
    before = refs(code_lab)
    round = run_to_verdict(code_lab, better=False)
    assert "v002 was rolled back" in answers(round)[-1]
    assert refs(code_lab) == before and not (code_lab.records / "r001.md").exists()


@pytest.mark.parametrize("ends", ["go on", "stop"])
def test_a_branch_of_somebody_else_is_never_moved(code_lab: Lab, ends: str) -> None:
    git(code_lab.root, "branch", BRANCH)
    head = last_commit(code_lab.root)
    round = steps(code_lab, CHANGE, MEASURE, RECIPE)
    go_on(round)
    with pytest.raises(RoundError, match=f"{BRANCH} is there already with other content"):
        approve(round)
    assert git(code_lab.root, "rev-parse", BRANCH).stdout.strip() == head
    git(code_lab.root, "branch", "-m", BRANCH, "mine")
    if ends == "stop":
        stop(round)
        assert record(code_lab)["written"]
    else:
        assert go_on(round).waiting
    assert git(code_lab.root, "rev-parse", f"{BRANCH}^").stdout.strip() == head


def test_writing_the_branch_again_after_a_crash_changes_nothing(code_lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    def crash(*_: Any) -> None:
        raise OSError("the disk is full")

    round = steps(code_lab, CHANGE, MEASURE, RECIPE)
    go_on(round)
    with monkeypatch.context() as patch:
        patch.setattr("harness.improve_code.description", crash)
        with pytest.raises(OSError, match="disk"):
            approve(round)
    first = git(code_lab.root, "rev-parse", BRANCH).stdout
    assert go_on(round).waiting
    assert git(code_lab.root, "rev-parse", BRANCH).stdout == first and (code_lab.records / "r001.md").exists()


def test_the_evaluation_uses_the_changed_middleware(code_lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    """All of it is real but the checks and the model, which solves the task only if its prompt has the new rule.

    Only the changed `Guides` add that rule, so the unchanged code cannot pass.
    """
    monkeypatch.setattr("harness.evals.make_runner", lambda _: LocalRunner())
    root = code_lab.root
    shutil.copytree(CHECKOUT / "src", root / "src", dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
    guides = (root / PARTS / "guides.py").read_text()
    old = "{path.read_text().strip()}"
    assert guides.count(old) == 1
    changed = guides.replace(old, f"{old} {RULE.strip()}")
    [code, _] = tomllib.loads((CHECKOUT / "practice/easy/solutions/chunk.toml").read_text())["edit"]
    solved = (CHECKOUT / "practice/easy/workspace" / code["file"]).read_text() + code["new"]

    def reply(request: str) -> dict[str, Any]:
        done = json.loads(request)["messages"][-1]["role"] == "tool"
        if done or not ("In guides.py" in request or RULE.strip() in request):
            return {"content": "done"}
        path, text = (f"{PARTS}/guides.py", changed) if "In guides.py" in request else (code["file"], solved)
        arguments = json.dumps({"path": path, "content": text})
        function = {"name": "write_file", "arguments": arguments}
        return {"content": None, "tool_calls": [{"id": "c1", "type": "function", "function": function}]}

    with provider(reply) as server:
        settings = (
            f'[models.worker]\nbase_url = "{server.url}"\n'
            '[harness]\nparts = ["Guides", "Budget"]\nmax_attempts = 1\nmax_steps = 4\n'
        )
        for path in (code_lab.settings, root / "versions/v001/harness.toml"):
            path.write_text(settings)
        with_real_graders(code_lab)
        graders = code_lab.suite.root / "graders", code_lab.suite.root / "held-out/graders"
        shutil.copyfile(graders[0] / "chunk.py", graders[1] / "secret.py")
        commit(root, "all of the code")
        change = call(
            "propose_change", changed="Guides add a rule.", why="It is missing.", task="In guides.py, add it."
        )
        improver = free((change, MEASURE, RECIPE))
        bench = Bench(code_lab, "r001", lambda c: {"model": session_models(c, c.harness.parts)[0]}, workers=2)
        round = Steps(code_lab, bench, lambda _: improver, level="code", runner=lambda *_: FakeRunner())
        go_on(round)
        approve(round)
    assert "pass_rate: 0% to 100%" in answers(round)[-1]
    assert git(root, "show", f"{BRANCH}:{PARTS}/guides.py").stdout == changed
    measured = {path.parent.parent for path in code_lab.runs.glob("measured/*/*/outcomes.jsonl")}
    assert len(measured) == 2  # the version in use and the changed one share no run


def test_the_files_of_a_change_decide_which_runs_count(code_lab: Lab) -> None:
    bench = Bench(code_lab, "r001", lambda _: {})
    others = [bench.with_code({f"{PARTS}/budget.py": text}, cast(Any, None)) for text in ("LIMIT = 2\n", "LIMIT = 3\n")]
    folders = {b._folders(Config(), "", "eval", 1)[0] for b in (bench, *others)}
    assert len(folders) == 3
    (code_lab.suite.root / "graders/chunk.py").write_text("")
    with pytest.raises(RoundError, match="cannot be compared"):
        bench.with_code({}, cast(Any, None))


def test_sessions_at_the_same_time_share_the_rate_limit() -> None:
    config = parse_config("[models.worker]\nrequests_per_minute = 30\n[models.reviewer]\n", env={})
    shared = shared_rate(config, 3)
    assert (shared.model().requests_per_minute, shared.model("reviewer").requests_per_minute) == (10, None)
