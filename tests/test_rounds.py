"""A round, with a scripted improver in a small checkout. Nothing is measured, except in the tests of `Bench`."""

import json
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import pytest
from langchain_core.exceptions import ModelError
from langchain_core.messages import AIMessage
from scripted import ScriptedModel, Step, call, say

from harness import cli
from harness.config import Config, parse_config
from harness.evals import EvalStopped
from harness.improve import MAX_REPLIES, Decision, Steps, go_on, status, stop
from harness.results import Outcome
from harness.rounds import Bench, Lab, Measured, RoundError, only_one
from harness.versions import FILES

ROOT = Path(__file__).parent.parent
RULE = "- Run the tests early.\n"
YES = Decision(True, "Ada")
CHANGE = call(
    "propose_change", changed="A rule about tests.", why="Two runs never ran them.", agents_md="# lumen\n" + RULE
)
RECIPE = call(
    "propose_recipe",
    why="Rules helped more than limits.",
    recipe="# Recipe 2\n\nRead what failed, then add one rule that is short.\n",
)
MEASURE = call("run_evaluation")


@dataclass
class FakeBench:
    """Scores by rule: with `RULE` 8 of 10 held-out tasks pass, without it 6."""

    with_rule: int = 8
    measured: list[str] = field(default_factory=list)
    problem: Exception | None = None

    def measure(self, name: str, config: Config, rules: str, split: str, repeat: int) -> list[Outcome]:
        if self.problem:
            raise self.problem
        self.measured.append(f"{name} {split} x{repeat}")
        return [found.outcome for found in self.found(config, rules, split, repeat)]

    def found(self, config: Config, rules: str, split: str, repeat: int) -> list[Measured]:
        passed = self.with_rule if RULE in rules else 6
        runs = [
            Outcome("version", f"{split}-secret-{n}", "code", n < passed, "", 1, 60, dollars=0.1) for n in range(10)
        ]
        return [Measured(run, Path()) for run in runs]

    def failures(self, config: Config, rules: str, split: str) -> dict[str, str]:
        assert split != "held-out"
        return {f"{split}-secret-9": "Failed: 1 failed"}


@pytest.fixture
def lab(tmp_path: Path) -> Lab:
    """A checkout with what a round needs, and one task in each split."""
    lab = Lab(tmp_path / "harness-lab")
    for folder in ("versions", "recipes"):
        shutil.copytree(ROOT / folder, lab.root / folder)
    shutil.copytree(ROOT / "practice/easy/workspace", lab.suite.workspace)
    for file in ("harness.toml", "improve.toml"):
        shutil.copyfile(ROOT / file, lab.root / file)
    lab.rules.write_text("# lumen\n")
    for file in ("tasks/chunk.toml", "graders/chunk.py"):
        for name in ("chunk", "secret"):
            target = lab.suite.root / file.replace("chunk", name)
            target.parent.mkdir(exist_ok=True)
            target.write_text((ROOT / "practice/easy" / file).read_text().replace('id = "chunk"', f'id = "{name}"'))
    (lab.suite.root / "splits.toml").write_text('eval = ["chunk"]\nheld-out = ["secret"]\ntiny = ["chunk"]\n')
    return lab


def steps(lab: Lab, *script: Step, bench: Any = None) -> Steps:
    model = ScriptedModel(script)
    return Steps(lab, cast(Bench, bench or FakeBench()), lambda config: model)


def files(lab: Lab) -> dict[str, str]:
    """All that a round may change, except its own notes in `runs/`."""
    return {
        str(path.relative_to(lab.root)): path.read_text()
        for path in lab.root.rglob("*")
        if path.is_file() and "runs" not in path.parts
    }


def sent(steps: Steps) -> list[list[dict[str, Any]]]:
    model = steps.model(Config())
    assert isinstance(model, ScriptedModel)
    return model.calls


def answers(steps: Steps) -> list[str]:
    """What the tools answered, as the improver last read it."""
    return [str(message["content"]) for message in sent(steps)[-1] if message["role"] == "tool"]


def test_nothing_happens_after_a_proposal_until_it_is_approved(lab: Lab) -> None:
    before = files(lab)
    bench = FakeBench()
    round = steps(lab, CHANGE, MEASURE, bench=bench)
    found = go_on(round)
    assert found.waiting and found.waiting["what"] == "a new version"
    assert {"+- Run the tests early.", "Why: Two runs never ran them."} <= set(found.waiting["text"].splitlines())
    assert go_on(round).waiting == found.waiting  # asking again neither decides nor goes on
    assert bench.measured == ["v001 eval x1", "v001 held-out x2"] and len(sent(round)) == 1
    assert files(lab) == before


def test_a_round_keeps_a_better_version_and_a_better_recipe(lab: Lab) -> None:
    round = steps(lab, call("read_results", about="scores"), CHANGE, MEASURE, RECIPE)
    go_on(round)
    found = go_on(round, YES)
    assert found.waiting and found.waiting["what"] == "a new recipe"
    assert "Pass" not in answers(round)[1] and answers(round)[1].startswith("Approved as v002")
    assert "v002 was kept" in answers(round)[2] and "pass_rate: 60% to 80%" in answers(round)[2]
    folder = lab.root / "versions/v002"
    assert lab.rules.read_text() == (folder / "AGENTS.md").read_text() == "# lumen\n" + RULE
    assert lab.settings.read_text() == (folder / "harness.toml").read_text()
    assert 'approved_by = "Ada"' in (folder / "version.toml").read_text()
    assert {path.name for path in folder.iterdir()} == set(FILES)

    over = go_on(round, YES)
    assert over.state["ended"] == "finished" and not over.waiting
    assert (lab.root / "recipes/r002.md").read_text().startswith("# Recipe 2")
    record = json.loads((lab.records / "r001.json").read_text())
    assert record["version"] == "v001" and record["recipe"] == "r001" and record["tried"]["name"] == "v002"
    assert record["verdict"]["kept"] and record["verdict"]["held_out"]["before"]["pass_rate"] == 0.6
    assert [(d["about"], d["approved"], d["by"]) for d in record["decisions"]] == [
        ("version", True, "Ada"),
        ("recipe", True, "Ada"),
    ]
    assert record["limits"] == (ROOT / "improve.toml").read_text()
    assert status(round) is None
    more = call("propose_change", changed="More steps for it.", why="Runs ended early.", agents_md="# lumen, longer\n")
    assert go_on(steps(lab, more)).round == "r002"


def test_a_version_that_is_no_better_is_rolled_back(lab: Lab) -> None:
    before = files(lab)
    round = steps(lab, CHANGE, MEASURE, RECIPE, bench=FakeBench(with_rule=6))
    go_on(round)
    go_on(round, YES)
    assert "v002 was rolled back" in answers(round)[-1]
    assert files(lab) == before
    go_on(round, YES)
    again = steps(lab, call("read_results", about="earlier_rounds"), CHANGE)
    assert go_on(again).state["version"] == "v001"
    assert "v002, based on v001: A rule about tests." in answers(again)[0]


def test_a_rejection_reaches_the_improver_with_its_reason(lab: Lab) -> None:
    round = steps(lab, CHANGE, CHANGE)
    go_on(round)
    found = go_on(round, Decision(False, "Ada", "The rule is there already."))
    assert answers(round) == ["Rejected by a person: The rule is there already."]
    assert found.waiting and not found.state["tried"]
    assert found.state["decisions"][0]["reason"] == "The rule is there already."


@pytest.mark.parametrize("approved", [False, True])
def test_a_round_stopped_before_its_verdict_changes_nothing(lab: Lab, approved: bool) -> None:
    before = files(lab)
    round = steps(lab, CHANGE, ModelError("no answer"))
    go_on(round)
    if approved:
        with pytest.raises(ModelError):
            go_on(round, YES)
    stop(round)
    record = json.loads((lab.records / "r001.json").read_text())
    assert record["ended"] == "stopped by a person" and record["verdict"] is None
    (lab.records / "r001.json").unlink()
    assert files(lab) == before


def test_a_round_goes_on_from_its_interrupt_after_a_restart(lab: Lab) -> None:
    waiting = go_on(steps(lab, CHANGE)).waiting
    bench = FakeBench()
    restarted = steps(lab, MEASURE, RECIPE, bench=bench)
    found = status(restarted)
    assert found and found.waiting == waiting
    found = go_on(restarted, YES)
    assert found.state["tried"] and found.state["verdict"] and found.state["verdict"]["kept"]
    assert bench.measured[-2:] == ["v002 eval x1", "v002 held-out x2"]


@pytest.mark.parametrize("problem", [EvalStopped("daily limit"), KeyboardInterrupt()])
def test_a_stop_while_measuring_loses_nothing(lab: Lab, problem: Any) -> None:
    round = steps(lab, CHANGE, MEASURE, RECIPE)
    go_on(round)
    round.bench.problem = problem  # type: ignore[attr-defined]
    with pytest.raises(type(problem)):
        go_on(round, YES)
    round.bench.problem = None  # type: ignore[attr-defined]
    found = go_on(round)
    assert found.waiting and found.waiting["what"] == "a new recipe"
    assert found.state["verdict"] and found.state["verdict"]["kept"]


SETTINGS = (ROOT / "harness.toml").read_text()


@pytest.mark.parametrize(
    ("change", "answer"),
    [
        ({"harness_toml": SETTINGS.replace('kind = "docker"', 'kind = "local"')}, "sandbox.kind: no proposal may"),
        ({"harness_toml": SETTINGS.replace("max_steps = 25", "max_steps = [")}, "harness.toml: "),
        ({"harness_toml": SETTINGS.replace("max_steps = 25", 'max_steps = "many"')}, "harness.max_steps: "),
        ({"harness_toml": SETTINGS + "# only a comment\n"}, "it changes nothing"),
        ({"agents_md": "# lumen\n\x1b[8mhidden\n"}, "use only printable characters"),
    ],
)
def test_a_refused_proposal_goes_back_without_reaching_a_person(lab: Lab, change: dict[str, str], answer: str) -> None:
    refused = call("propose_change", changed="Another setting.", why="It may help the worker.", **change)
    round = steps(lab, refused, CHANGE)
    found = go_on(round)
    assert found.waiting and "A rule about tests." in found.waiting["text"]
    assert answer in answers(round)[0]


def test_the_steps_of_a_round_have_an_order(lab: Lab) -> None:
    round = steps(lab, MEASURE, RECIPE, call("merge"), CHANGE, CHANGE, MEASURE, MEASURE, CHANGE, RECIPE)
    go_on(round)
    assert [answer.split(";")[0] for answer in answers(round)] == [
        "error: there is no approved version",
        "error: first propose a change and measure it",
        "error: unknown tool 'merge'. Available: read_results, propose_change, run_evaluation, propose_recipe",
    ]
    go_on(round, YES)
    after = [answer.split(";")[0] for answer in answers(round)[4:]]
    assert after[0] == "error: a version was approved already in this round, and a round measures only one"
    assert after[2] == "error: it is measured already" and after[3] == after[0]


def test_the_improver_reads_nothing_of_held_out_tasks_but_averages(lab: Lab) -> None:
    readings = [call("read_results", about=about) for about in ("scores", "version", "earlier_rounds")]
    round = steps(lab, *readings, CHANGE, MEASURE, RECIPE)
    go_on(round)
    go_on(round, YES)
    read = json.dumps(sent(round))
    assert "eval-secret-3" in read and "Held-out tasks, averages only:" in read
    assert "held-out-secret" not in read
    with pytest.raises(ValueError, match="nothing but the scores"):
        Bench(lab, "r001", models).failures(Config(), "", "held-out")


def test_an_improver_that_gets_nowhere_ends_the_round(lab: Lab) -> None:
    round = steps(lab, *[say("Let me think."), AIMessage("")] * MAX_REPLIES)
    found = go_on(round)
    assert found.state["ended"] == f"stopped: the improver used its {MAX_REPLIES} replies"
    assert "you called no tool" in sent(round)[1][-1]["content"]
    assert (lab.records / "r001.json").exists()


def test_files_changed_by_hand_are_not_overwritten(lab: Lab) -> None:
    round = steps(lab, CHANGE, MEASURE)
    go_on(round)
    lab.rules.write_text("# mine\n")
    with pytest.raises(RoundError, match=r"AGENTS\.md was changed since the round began"):
        go_on(round, YES)
    assert lab.rules.read_text() == "# mine\n"


def test_a_decision_needs_a_proposal(lab: Lab) -> None:
    with pytest.raises(RoundError, match="no proposal waits"):
        go_on(steps(lab), YES)
    with pytest.raises(RoundError, match="no round in progress"):
        stop(steps(lab))


def test_only_one_process_works_on_a_round(lab: Lab) -> None:
    with only_one(lab.runs), pytest.raises(RoundError, match="another"), only_one(lab.runs):
        pass
    with only_one(lab.runs):
        pass


LOCAL = parse_config('[sandbox]\nkind = "local"\n[harness]\nparts = ["Budget"]\nmax_attempts = 1\n', env={})


def models(config: Config) -> dict[str, Any]:
    return {"model": ScriptedModel([say("done")])}


def test_a_measurement_is_found_again_until_something_changes(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[str] = []
    bench = Bench(lab, "r001", models, progress=lambda outcome: ran.append(outcome.task))
    assert [o.passed for o in bench.measure("v001", LOCAL, "# lumen\n", "eval", 2)] == [False, False]
    assert ran == ["chunk", "chunk"]
    traces = list(lab.runs.glob("measured/*/eval-*/r001-1/version/chunk/trace.jsonl"))
    assert len(traces) == 2 and '"harness": "v001 at ' in traces[0].read_text()
    assert (traces[0].parent / "workspace/AGENTS.md").read_text() == "# lumen\n"
    assert "--- grader ---\n" in bench.failures(LOCAL, "# lumen\n", "eval")["chunk"]

    lab.rules.write_text("# lumen\n" + RULE)  # a version that was kept
    assert len(bench.measure("v001", LOCAL, "# lumen\n", "eval", 2)) == 2 and len(ran) == 2
    bench.measure("v002", LOCAL, "# lumen\n" + RULE, "eval", 1)
    assert len(ran) == 3
    grader = lab.suite.root / "graders/chunk.py"
    grader.write_text(grader.read_text() + "\n")
    bench.measure("v001", LOCAL, "# lumen\n", "eval", 1)
    assert len(ran) == 4


def test_measuring_goes_on_with_the_runs_that_are_missing(lab: Lab) -> None:
    (lab.suite.root / "splits.toml").write_text('eval = ["chunk", "secret"]\nheld-out = []\ntiny = []\n')
    ran: list[str] = []

    def stop_after_one(outcome: Outcome) -> None:
        ran.append(outcome.task)
        if len(ran) == 1:
            raise KeyboardInterrupt

    bench = Bench(lab, "r001", models, progress=stop_after_one)
    with pytest.raises(KeyboardInterrupt):
        bench.measure("v001", LOCAL, "", "eval", 1)
    assert len(bench.measure("v001", LOCAL, "", "eval", 1)) == 2
    assert ran == ["chunk", "secret"]
    with pytest.raises(RoundError, match="no tasks in the split tiny"):
        bench.measure("v001", LOCAL, "", "tiny", 1)


@pytest.fixture
def improve(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> Callable[..., int]:
    model = ScriptedModel([CHANGE, CHANGE, MEASURE, RECIPE])
    monkeypatch.setattr(cli, "Lab", lambda: lab)
    monkeypatch.setattr(cli, "Bench", lambda *_: FakeBench())
    monkeypatch.setattr(cli, "role_model", lambda *_: model)
    monkeypatch.setattr(cli, "person", lambda _: "Ada")
    return lambda *options: cli.main(["improve", *options])


def test_the_commands_of_a_round(lab: Lab, improve: Callable[..., int], capsys: pytest.CaptureFixture[str]) -> None:
    assert improve("--status") == 0
    assert "no round in progress" in capsys.readouterr().out
    assert improve() == 0
    out = capsys.readouterr().out
    assert "The improver proposes a new version." in out and "+- Run the tests early." in out
    assert improve("--reject", "Say it shorter.") == 0
    assert improve("--status") == 0
    assert "r001 · started" in capsys.readouterr().out
    assert improve("--approve") == 0
    assert "v002 was kept: pass_rate: 60% to 80%" in capsys.readouterr().out
    assert improve("--stop") == 0
    assert "r001 is over" in capsys.readouterr().out
    assert improve("--stop") == 1
    assert "there is no round in progress" in capsys.readouterr().err


def test_a_rejection_needs_a_reason(improve: Callable[..., int], capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        improve("--reject", " ")
    assert "must say why" in capsys.readouterr().err


def test_a_wrong_improve_toml_starts_nothing(
    lab: Lab, improve: Callable[..., int], capsys: pytest.CaptureFixture[str]
) -> None:
    (lab.root / "improve.toml").write_text("[round]\n")
    assert improve() == 2
    assert "improve.toml: objectives: Field required" in capsys.readouterr().err
    assert not lab.runs.exists()
