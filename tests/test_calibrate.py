from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from scripted import ScriptedModel, call, say, used

from harness import cli
from harness.calibrate import Calibration, calibrations
from harness.grading import Suite
from harness.results import Outcome
from harness.tools.shell import Outcome as Output

SPLITS = "# The comment stays.\neval = []\nheld-out = []\ntiny = []\n"
SOLUTION = '[[edit]]\nfile = "src/solved.py"\nnew = "SOLVED = True\\n"\n'
SOLVE = [call("write_file", path="src/solved.py", content="SOLVED = True\n"), say("done")]
GIVE_UP = [say("done")]
STEPS = 4


class SolvedPasses:
    """Every tool is content, except the tests in a project without the solution."""

    def run(self, argv: list[str], cwd: Path, timeout: float) -> Output:
        return Output(1 if argv[0] == "pytest" and not (cwd / "src/solved.py").exists() else 0, "")

    def interrupt(self) -> None:
        pass


def write_candidate(root: Path, task: str, solution: str = SOLUTION) -> None:
    contents = {
        f"tasks/{task}.toml": f'id = "{task}"\ngoal = "Create src/solved.py"\nacceptance = ["it is solved"]\n',
        f"graders/{task}.py": "def test_hidden() -> None:\n    pass\n",
        f"solutions/{task}.toml": solution,
        f"setups/{task}.toml": '[[edit]]\nfile = "src/bug.py"\nnew = "BUG = True\\n"\n',
        f"origins/{task}.toml": 'kind = "conventions"\nmade = "by hand"\n',
    }
    for name, text in contents.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)


Command = Callable[..., int]


@pytest.fixture
def command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Command:
    """Runs `calibrate` with a script for the model, in a folder with an empty hard suite."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "make_runner", lambda config: SolvedPasses())
    for folder in ("hard/workspace/src", "hard/workspace/tests", "hard/tasks"):
        Path(folder).mkdir(parents=True)
    Path("hard/workspace/tests/test_own.py").touch()
    Path("hard/splits.toml").write_text(SPLITS)
    Path("DATA.md").write_text("# Practice data\n")
    Path("evals.toml").write_text('[[config]]\nname = "bare"\nparts = ["Budget"]\n')
    Path("harness.toml").write_text(
        f'[models.worker]\nmodel = "strong"\n[harness]\nmax_steps = {STEPS}\n'
        "[prices.strong]\ninput = 1.0\noutput = 1.0\n"
    )

    def command(script: list[Any], *options: str) -> int:
        model = ScriptedModel(script, "strong")
        monkeypatch.setattr(cli, "chat_models", lambda config, parts: (model, None, None))
        # the copy for each run has to go on with the same script
        monkeypatch.setattr(ScriptedModel, "model_copy", lambda self: self)
        return cli.main(["calibrate", "--candidates", "new", "--hard", "hard", *options])

    return command


def files(root: Path) -> set[str]:
    return {str(path.relative_to(root)) for path in root.rglob("*") if path.is_file()}


def test_only_a_candidate_that_the_bare_model_mostly_fails_is_admitted(
    command: Command, capsys: pytest.CaptureFixture[str]
) -> None:
    write_candidate(Path("new"), "easy")
    write_candidate(Path("new"), "hard")
    assert command([*SOLVE, *SOLVE, *GIVE_UP, *GIVE_UP, *SOLVE, *GIVE_UP]) == 0
    names = {f"{folder}/hard.toml" for folder in ("tasks", "solutions", "setups", "origins")}
    assert files(Path("hard")) - {"workspace/tests/test_own.py", "splits.toml"} == names | {"graders/hard.py"}
    assert Path("hard/splits.toml").read_text() == (
        '# The comment stays.\neval = [\n  "hard",\n]\nheld-out = []\ntiny = [\n  "hard",\n]\n'
    )
    out = capsys.readouterr().out
    assert "easy: passed 2 of 3: not admitted" in out and "hard: passed 1 of 3: admitted to eval" in out


def test_the_outcome_is_recorded_for_every_task(command: Command) -> None:
    write_candidate(Path("new"), "easy")
    write_candidate(Path("new"), "hard")
    assert command([*SOLVE, *SOLVE, *GIVE_UP, *GIVE_UP], "--repeat", "2") == 0
    write_candidate(Path("new"), "later")
    Path("DATA.md").write_text(Path("DATA.md").read_text() + "\nThe end.\n")
    assert command([*GIVE_UP, *GIVE_UP], "--repeat", "2", "--tasks", "later") == 0
    head, _, *rows, blank, end = Path("DATA.md").read_text().split("\n")[4:-1]
    assert head.startswith("| Task | Kind | Model |") and (blank, end) == ("", "The end.")
    cells = [[cell.strip() for cell in row.split("|")[1:-1]] for row in rows]
    assert [[*row[:3], *row[4:8]] for row in cells] == [
        ["easy", "conventions", "strong", "2", "2", "0", "not admitted"],
        ["hard", "conventions", "strong", "2", "0", "0", "admitted to eval"],
        ["later", "conventions", "strong", "2", "0", "0", "admitted to eval"],
    ]


def test_the_answers_of_a_held_out_task_go_to_their_own_folder(command: Command) -> None:
    write_candidate(Path("new"), "secret")
    assert command([*GIVE_UP, *GIVE_UP], "--repeat", "2", "--split", "held-out") == 0
    suite = Suite(Path("hard"))
    assert suite.splits() == {"eval": [], "held-out": ["secret"], "tiny": []}
    answers = {f"held-out/{name}" for name in ("graders/secret.py", "solutions/secret.toml", "setups/secret.toml")}
    assert files(Path("hard")) - {"workspace/tests/test_own.py", "splits.toml"} == answers | {
        "tasks/secret.toml",
        "origins/secret.toml",
    }


def test_a_run_that_a_limit_ended_does_not_make_a_task_hard(command: Command) -> None:
    write_candidate(Path("new"), "long")
    too_long = [call("list_files")] * STEPS
    assert command([*too_long, *too_long, *GIVE_UP]) == 0
    assert Suite(Path("hard")).splits()["eval"] == []
    assert "| 3 | 0 | 2 | not admitted |" in Path("DATA.md").read_text()


@pytest.mark.parametrize(
    ("passed", "stopped", "hard"), [(0, 0, True), (1, 0, True), (2, 0, False), (0, 2, False), (1, 1, False)]
)
def test_most_of_three_runs_have_to_fail(passed: int, stopped: int, hard: bool) -> None:
    assert Calibration("a", 3, passed, stopped).hard == hard


def test_half_of_the_runs_are_not_most() -> None:
    assert not Calibration("a", 4, 2, 0).hard


def test_a_task_without_all_its_runs_is_not_judged() -> None:
    a, b = (Outcome("bare", task, "code", False, "", 1, 1, finished=True) for task in "ab")
    assert calibrations([a, a, b], 2) == [Calibration("a", 2, 0, 0)]


def test_a_broken_or_known_task_costs_no_model_call(command: Command, capsys: pytest.CaptureFixture[str]) -> None:
    write_candidate(Path("new"), "broken", solution='[[edit]]\nfile = "src/other.py"\nnew = ""\n')
    write_candidate(Path("new"), "known")
    write_candidate(Path("hard"), "known")
    assert command([]) == 1  # a call would raise: the script is empty
    out = capsys.readouterr().out
    assert "broken: not tried: the reference solution fails the hidden tests" in out
    assert "known: not tried: there is a hard task with this id already" in out
    assert Path("DATA.md").read_text() == "# Practice data\n"


def test_the_command_shows_what_it_cost(command: Command, capsys: pytest.CaptureFixture[str]) -> None:
    write_candidate(Path("new"), "hard")
    assert command([used(say("done"), 1_000_000)] * 2, "--repeat", "2") == 0
    assert "cost: $2.00" in capsys.readouterr().out


def test_the_command_names_what_is_missing(command: Command, capsys: pytest.CaptureFixture[str]) -> None:
    assert command([]) == 2
    assert "error: no such candidates in new" in capsys.readouterr().err
    write_candidate(Path("new"), "hard")
    Path("evals.toml").write_text('[[config]]\nname = "full"\n')
    assert command([]) == 2
    assert 'no configuration "bare" in evals.toml' in capsys.readouterr().err
    with pytest.raises(SystemExit):
        command([], "--repeat", "1")
