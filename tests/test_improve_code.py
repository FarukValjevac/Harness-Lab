"""Rounds that improve the code, with a scripted improver and coder in a small checkout. No check really runs."""

import json
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import pytest
from langchain_core.exceptions import ModelError
from scripted import Step, call, free, say
from test_rounds import FakeBench, answers, approve, lab, record, reject, sent
from test_shell import docker_available, docker_calls

from harness import cli
from harness.config import Config, parse_config
from harness.fence import load_settings
from harness.improve import State, Status, Steps, go_on, is_code, status, stop
from harness.improve_code import CHECKS, PARTS, allowed_files, clean_copy, code_runner, coder_config
from harness.models import RateLimited
from harness.parts.tools import ToolError
from harness.purse import spent
from harness.repo import commit, git, last_commit
from harness.rounds import Bench, Lab, RoundError
from harness.tools.shell import DockerRunner, Outcome, Runner
from harness.versions import CHECKOUT

__all__ = ["docker_calls", "lab"]  # fixtures
SETTINGS = '[sandbox]\nkind = "local"\n[harness]\nparts = ["Budget"]\n'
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
    """Passes every check but the one that `fails`."""

    fails: str = ""
    ran: list[str] = field(default_factory=list)
    seen: dict[str, str] = field(default_factory=dict)
    """The files of the copy that was checked."""

    def run(self, argv: list[str], cwd: Path, timeout: float) -> Outcome:
        self.ran.append(" ".join(argv))
        self.seen = {
            str(p.relative_to(cwd)): p.read_text() for p in cwd.rglob("*") if p.is_file() and ".git" not in p.parts
        }
        failed = self.fails and argv == CHECKS[self.fails]
        return Outcome(1, "a first line\n" * 100 + "the reason at the end") if failed else Outcome(0, "")


@dataclass
class CodeBench(FakeBench):
    coder: Any = None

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
        ".gitignore": "runs/\n__pycache__/\n",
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

    with pytest.raises(RoundError, match="cannot be measured yet"):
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


def test_the_checked_copy_lacks_the_held_out_tasks(code_lab: Lab) -> None:
    runner = FakeRunner()
    go_on(steps(code_lab, CHANGE, runner=runner))
    assert "practice/hard/graders/chunk.py" in runner.seen and "results/README.md" in runner.seen
    [copy] = code_lab.runs.glob("rounds/r001/coder-1/checks")
    assert git(copy, "ls-files", f"{PARTS}/budget.py").stdout  # some tests ask git which files there are
    assert not [name for name in runner.seen if "secret" in name or "held-out" in name]
    assert runner.seen["practice/hard/splits.toml"] == 'eval = ["chunk"]\nheld-out = []\ntiny = ["chunk"]\n'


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
    settings = load_settings()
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


def test_commands_without_a_sandbox_get_no_key_and_the_code_of_the_copy(
    code_lab: Lab, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("SOME_API_KEY", "sesame-open")
    copy = tmp_path / "copy"
    (copy / "src/harness").mkdir(parents=True)
    (copy / "src/harness/__init__.py").touch()
    runner = code_runner(code_lab, last_commit(code_lab.root), copy, parse_config(SETTINGS, env={}))
    script = "import harness, os; print(harness.__file__); print(*os.environ)"
    where, names = runner.run(["python", "-c", script], copy, 30).output.splitlines()
    assert Path(where) == copy / "src/harness/__init__.py"
    assert set(names.split()) <= {"PATH", "HOME", "LANG", "TMPDIR", "TZ", "PYTHONPATH", "LC_CTYPE"}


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
    for argv in (CHECKS["ruff"], CHECKS["mypy"], ["pytest", "-q", "tests/parts"], ["git", "--version"]):
        outcome = runner.run(argv, copy, 600)
        assert outcome.exit_code == 0, outcome.output


def test_the_command_starts_a_round_on_the_code(
    code_lab: Lab, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    improver = free([call("read_results", about="code"), CHANGE])
    monkeypatch.setattr(cli, "Lab", lambda: code_lab)
    monkeypatch.setattr(cli, "Bench", lambda *_: CodeBench(coder=free([say("done")])))
    monkeypatch.setattr(cli, "role_model", lambda *_: improver)
    assert cli.main(["improve", "--level", "code"]) == 1  # the improver's script is over
    assert improver.calls[1][-1]["content"] == "budget.py\ncitations.py"
    assert "the coder changed nothing" in improver.calls[2][-1]["content"]
    capsys.readouterr()


def test_a_saved_round_without_a_level_is_about_settings() -> None:
    assert not is_code(State())
