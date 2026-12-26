"""A round, with a scripted improver in a small checkout. Nothing is measured, except in the tests of `Bench`."""

import json
import shutil
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import pytest
from langchain_core.exceptions import ModelError
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.checkpoint.sqlite import SqliteSaver
from scripted import ScriptedModel, Step, call, free, say
from settings import IMPROVE

from harness import cli
from harness.config import Config, parse_config
from harness.evals import EvalStopped
from harness.improve import MAX_REPLIES, Decision, Status, Steps, go_on, status, stop
from harness.models import MissingKeyError
from harness.parts.tools import SandboxError
from harness.repo import git
from harness.results import UNGRADED, Outcome
from harness.rounds import Bench, Lab, Measured, RoundError, only_one
from harness.versions import FILES

ROOT = Path(__file__).parent.parent
RULE = "- Run the tests early.\n"
CHANGE = call(
    "propose_change", changed="A rule about tests.", why="Two runs never ran them.", agents_md="# lumen\n" + RULE
)
RECIPE = call(
    "propose_recipe",
    why="Rules helped more than limits.",
    recipe="# Recipe 2\n\nRead what failed, then add one rule that is short.\n",
)
MEASURE = call("run_evaluation")
READ = call("read_results", about="failed_run", run="eval-secret-9")
NOTHING = call("nothing_to_propose", why="It failed\nby chance.")


@dataclass
class FakeBench:
    """Scores by rule: how many of the 10 tasks of a split pass with `RULE`, and without it."""

    with_rule: int = 8
    without_rule: int = 6
    measured: list[str] = field(default_factory=list)
    problem: Exception | None = None
    left: int = 0
    """Runs that are missing for each split of the version with `RULE`."""

    def missing(self, config: Config, rules: str, split: str, repeat: int) -> int:
        return self.left if RULE in rules else 0

    def measure(
        self, name: str, config: Config, rules: str, split: str, repeat: int, check: Callable[[], None]
    ) -> list[Outcome]:
        if self.problem:
            raise self.problem
        self.measured.append(f"{name} {split} x{repeat}")
        return [found.outcome for found in self.found(config, rules, split, repeat)]

    def found(self, config: Config, rules: str, split: str, repeat: int) -> list[Measured]:
        passed = self.with_rule if RULE in rules else self.without_rule
        runs = [
            Outcome("version", f"{split}-secret-{n}", "code", n < passed, "", 1, 60, dollars=0.1) for n in range(10)
        ]
        return [Measured(run, Path()) for run in runs]

    def models(self, config: Config) -> dict[str, Any]:
        return {}

    def failures(self, config: Config, rules: str, split: str) -> dict[str, str]:
        assert split != "held-out"
        return {f"{split}-secret-9": "Failed: 1 failed"}


SETTINGS = (ROOT / "versions/v001/harness.toml").read_text()
"""Not those of the checkout, which a person may have set to other models."""


@pytest.fixture
def lab(tmp_path: Path) -> Lab:
    """A checkout with what a round needs, and one task in each split."""
    lab = Lab(tmp_path / "harness-lab")
    shutil.copytree(ROOT / "versions/v001", lab.root / "versions/v001")  # as if there had been no round yet
    (lab.root / "recipes").mkdir()
    shutil.copyfile(ROOT / "recipes/r001.md", lab.root / "recipes/r001.md")
    shutil.copytree(ROOT / "practice/easy/workspace", lab.suite.workspace)
    lab.settings.write_text(SETTINGS)
    (lab.root / "improve.toml").write_text(IMPROVE)
    for rules in (lab.rules, lab.root / "versions/v001/AGENTS.md"):
        rules.write_text("# lumen\n")
    task = (ROOT / "practice/easy/tasks/chunk.toml").read_text()
    for folder in ("tasks", "graders"):
        (lab.suite.root / folder).mkdir()
    for name in ("chunk", "secret"):
        (lab.suite.root / f"tasks/{name}.toml").write_text(task.replace('id = "chunk"', f'id = "{name}"'))
        (lab.suite.root / f"graders/{name}.py").write_text("def test_it() -> None:\n    raise AssertionError\n")
    (lab.suite.root / "splits.toml").write_text('eval = ["chunk"]\nheld-out = ["secret"]\ntiny = ["chunk"]\n')
    return lab


def with_real_graders(lab: Lab) -> None:
    for name in ("chunk", "secret"):
        shutil.copyfile(ROOT / "practice/easy/graders/chunk.py", lab.suite.root / f"graders/{name}.py")


def steps(lab: Lab, *script: Step, bench: Any = None) -> Steps:
    model = free(script)
    return Steps(lab, cast(Bench, bench or FakeBench()), lambda config: model)


def waiting(round: Steps) -> str:
    """The id of the proposal that waits."""
    found = status(round)
    assert found and found.waiting
    return str(found.waiting["id"])


def approve(round: Steps) -> Status:
    return go_on(round, Decision(waiting(round), True, "Ada"))


def reject(round: Steps, reason: str) -> Status:
    return go_on(round, Decision(waiting(round), False, "Ada", reason))


def record(lab: Lab, name: str = "r001") -> dict[str, Any]:
    return cast(dict[str, Any], json.loads((lab.records / f"{name}.json").read_text()))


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
    found = approve(round)
    assert found.waiting and found.waiting["what"] == "a new recipe"
    assert "Pass" not in answers(round)[1] and answers(round)[1].startswith("Approved as v002")
    assert "v002 was kept" in answers(round)[2] and "pass_rate: 60% to 80%" in answers(round)[2]
    folder = lab.root / "versions/v002"
    assert lab.rules.read_text() == (folder / "AGENTS.md").read_text() == "# lumen\n" + RULE
    assert lab.settings.read_text() == (folder / "harness.toml").read_text()
    assert 'approved_by = "Ada"' in (folder / "version.toml").read_text()
    assert {path.name for path in folder.iterdir()} == set(FILES)

    over = approve(round)
    assert over.state["ended"] == "finished" and not over.waiting
    assert (lab.root / "recipes/r002.md").read_text().startswith("# Recipe 2")
    saved = record(lab)
    assert saved["version"] == "v001" and saved["recipe"] == "r001" and saved["tried"]["name"] == "v002"
    assert saved["verdict"]["kept"] and saved["verdict"]["held_out"]["before"]["pass_rate"] == 0.6
    assert [(d["about"], d["approved"], d["by"]) for d in saved["decisions"]] == [
        ("version", True, "Ada"),
        ("recipe", True, "Ada"),
    ]
    assert saved["limits"] == IMPROVE
    assert status(round) is None
    more = call("propose_change", changed="More steps for it.", why="Runs ended early.", agents_md="# lumen, longer\n")
    assert go_on(steps(lab, more)).round == "r002"


def test_a_version_that_is_no_better_is_rolled_back(lab: Lab) -> None:
    before = files(lab)
    round = steps(lab, CHANGE, MEASURE, RECIPE, bench=FakeBench(with_rule=6))
    go_on(round)
    approve(round)
    assert "v002 was rolled back" in answers(round)[-1]
    assert files(lab) == before
    approve(round)
    again = steps(lab, call("read_results", about="earlier_rounds"), CHANGE)
    assert go_on(again).state["version"] == "v001"
    assert "v002, based on v001: A rule about tests." in answers(again)[0]


def test_a_rejection_reaches_the_improver_with_its_reason(lab: Lab) -> None:
    round = steps(lab, CHANGE, CHANGE)
    go_on(round)
    found = reject(round, "The rule is there already.")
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
            approve(round)
    stop(round)
    assert record(lab)["ended"] == "stopped by a person" and record(lab)["verdict"] is None
    (lab.records / "r001.json").unlink()
    assert files(lab) == before


def test_a_round_goes_on_from_its_interrupt_after_a_restart(lab: Lab) -> None:
    first = go_on(steps(lab, CHANGE)).waiting
    bench = FakeBench()
    restarted = steps(lab, MEASURE, RECIPE, bench=bench)
    found = status(restarted)
    assert found and found.waiting == first
    found = approve(restarted)
    assert found.state["tried"] and found.state["verdict"] and found.state["verdict"]["kept"]
    assert bench.measured[-2:] == ["v002 eval x1", "v002 held-out x2"]


@pytest.mark.parametrize("problem", [EvalStopped("daily limit"), KeyboardInterrupt()])
def test_a_stop_while_measuring_loses_nothing(lab: Lab, problem: Any) -> None:
    round = steps(lab, CHANGE, MEASURE, RECIPE)
    go_on(round)
    round.bench.problem = problem  # type: ignore[attr-defined]
    with pytest.raises(type(problem)):
        approve(round)
    round.bench.problem = None  # type: ignore[attr-defined]
    found = go_on(round)
    assert found.waiting and found.waiting["what"] == "a new recipe"
    assert found.state["verdict"] and found.state["verdict"]["kept"]


@pytest.mark.parametrize(
    ("change", "answer"),
    [
        ({"harness_toml": SETTINGS.replace('kind = "docker"', 'kind = "local"')}, "sandbox.kind: no proposal may"),
        ({"harness_toml": SETTINGS.replace("max_steps = 25", "max_steps = [")}, "harness.toml: "),
        ({"harness_toml": SETTINGS.replace("max_steps = 25", 'max_steps = "many"')}, "harness.max_steps: "),
        ({"harness_toml": SETTINGS + "# only a comment\n"}, "it changes nothing"),
        ({"harness_toml": '[models]\nworker = "x"\n'}, "harness.toml: models.worker: has to be a table"),
        ({"harness_toml": "models = 3\n"}, "harness.toml: models: has to be a table"),
        ({"harness_toml": "a = " + "[" * 3000}, "harness.toml: its values are nested too deeply"),
        ({"harness_toml": SETTINGS.replace('    "Budget",', "#")}, 'may drop "Budget"'),
        (
            {"harness_toml": SETTINGS.replace("# base_url = ", "base_url = ").replace(":1234/v1", "/sesame/v1")},
            "models.worker.base_url: may only have a scheme",
        ),
        ({"agents_md": "# lumen\n\x1b[8mhidden\n"}, "use only printable characters"),
    ],
)
def test_a_refused_proposal_goes_back_without_reaching_a_person(lab: Lab, change: dict[str, str], answer: str) -> None:
    refused = call("propose_change", changed="Another setting.", why="It may help the worker.", **change)
    round = steps(lab, refused, CHANGE)
    found = go_on(round)
    assert found.waiting and "A rule about tests." in found.waiting["text"]
    assert answer in answers(round)[0] and "sesame" not in answers(round)[0]


def test_the_steps_of_a_round_have_an_order(lab: Lab) -> None:
    round = steps(lab, MEASURE, RECIPE, call("merge"), CHANGE, CHANGE, MEASURE, MEASURE, CHANGE, RECIPE)
    go_on(round)
    assert [answer.split(";")[0] for answer in answers(round)] == [
        "error: there is no approved version",
        "error: first propose a change and measure it",
        "error: unknown tool 'merge'. Available: read_results, propose_change, run_evaluation, propose_recipe, "
        "nothing_to_propose",
    ]
    approve(round)
    after = [answer.split(";")[0] for answer in answers(round)[4:]]
    assert after[0] == "error: a version was approved already in this round, and a round measures only one"
    assert after[2] == "error: it is measured already" and after[3] == after[0]


def test_the_improver_reads_nothing_of_held_out_tasks_but_averages(lab: Lab) -> None:
    readings = [call("read_results", about=about) for about in ("scores", "version", "earlier_rounds")]
    round = steps(lab, *readings, CHANGE, MEASURE, RECIPE)
    go_on(round)
    approve(round)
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


def test_a_round_with_no_failed_run_to_study_ends_before_the_improver_is_asked(lab: Lab) -> None:
    before = files(lab)
    round = steps(lab, bench=FakeBench(without_rule=10))
    ended = go_on(round).state["ended"]
    assert ended == "nothing to propose: v001 passed every task that the improver may study"
    assert record(lab)["ended"] == ended and not sent(round) and status(round) is None
    (lab.records / "r001.json").unlink()
    assert files(lab) == before


def test_the_improver_ends_the_round_with_a_reason_once_it_read_the_failed_runs(lab: Lab) -> None:
    wrong = call("read_results", about="failed_run", run="eval-secret-9", start=9999)
    round = steps(lab, NOTHING, wrong, NOTHING, READ, NOTHING)
    found = go_on(round)
    refused = "error: first read every failed run; you have not read eval-secret-9"
    assert answers(round)[0] == answers(round)[2] == refused
    assert found.state["ended"] == record(lab)["ended"] == "nothing to propose: It failed by chance."
    assert record(lab)["tried"] is None and status(round) is None
    again = steps(lab, call("read_results", about="earlier_rounds"), CHANGE)
    go_on(again)
    assert "r001, with recipe r001: nothing to propose: It failed by chance." in answers(again)[0]


def test_the_reason_counts_even_in_the_last_reply(lab: Lab) -> None:
    round = steps(lab, *[READ] * (MAX_REPLIES - 1), NOTHING)
    assert go_on(round).state["ended"] == "nothing to propose: It failed by chance."


def test_an_approved_version_is_measured_before_the_improver_can_end_the_round(lab: Lab) -> None:
    round = steps(lab, READ, CHANGE, NOTHING, MEASURE, NOTHING)
    go_on(round)
    found = approve(round)
    assert "error: v002 is approved; measure it with run_evaluation first" in answers(round)
    assert found.state["ended"] == "nothing to propose: It failed by chance."
    assert record(lab)["written"] and lab.version_in_use() == "v002"


def proposal(why: str = "It may help the worker.", **change: Any) -> AIMessage:
    return call("propose_change", changed="Another setting.", why=why, **change)


NO_SANDBOX = SETTINGS.replace('kind = "docker"', 'kind = "local"')
SAME = "nothing to propose: the last 3 proposals were all the same"
EMPTY = "nothing to propose: the last 3 proposals changed nothing"


@pytest.mark.parametrize(
    ("script", "ended"),
    [
        ([proposal(f"Reason number {n}.", harness_toml=NO_SANDBOX) for n in range(3)], SAME),
        ([proposal(harness_toml=NO_SANDBOX), READ] * 3, SAME),
        ([RECIPE] * 3, SAME),
        ([proposal(harness_toml=SETTINGS + f"# {n}\n") for n in range(3)], EMPTY),
        ([proposal(), proposal(agents_md=" "), proposal(agents_md="# lumen")], EMPTY),
    ],
)
def test_an_improver_that_goes_in_circles_ends_the_round(lab: Lab, script: list[Step], ended: str) -> None:
    round = steps(lab, *script)
    assert go_on(round).state["ended"] == record(lab)["ended"] == ended
    assert len([answer for answer in answers(round) if answer.startswith("error: ")]) == 2  # the third ends it


def test_different_proposals_go_on(lab: Lab) -> None:
    same, empty = proposal(harness_toml=NO_SANDBOX), proposal(agents_md="# lumen")
    broken = AIMessage('{"name": "propose_change", "arguments": {"agents_md": "}')
    other = proposal(harness_toml=NO_SANDBOX + "# other\n")
    script = [same, same, other, same, empty, empty, broken, broken, broken, same]
    script += [proposal(rules=f"# {n}") for n in range(3)]  # an argument that there is not
    assert go_on(steps(lab, *script, CHANGE)).waiting


def test_a_person_is_asked_until_the_same_proposal_was_rejected_three_times(lab: Lab) -> None:
    round = steps(lab, *[CHANGE] * 3)
    go_on(round)
    assert reject(round, "No.").waiting and reject(round, "No.").waiting
    assert reject(round, "No.").state["ended"] == SAME


def test_an_approved_version_is_still_measured_when_its_proposal_comes_again(lab: Lab) -> None:
    round = steps(lab, *[CHANGE] * 5, MEASURE, READ, RECIPE)
    go_on(round)
    found = approve(round).waiting
    assert found and found["what"] == "a new recipe"


def test_files_changed_by_hand_are_not_overwritten(lab: Lab) -> None:
    round = steps(lab, CHANGE, MEASURE)
    go_on(round)
    lab.rules.write_text("# mine\n")
    with pytest.raises(RoundError, match=r"AGENTS\.md was changed since the round began"):
        approve(round)
    assert lab.rules.read_text() == "# mine\n"


def test_a_decision_needs_a_proposal(lab: Lab) -> None:
    with pytest.raises(RoundError, match="no proposal waits"):
        go_on(steps(lab), Decision("12345678", True, "Ada"))
    with pytest.raises(RoundError, match="no round in progress"):
        stop(steps(lab))


def test_only_one_process_works_on_a_round(lab: Lab) -> None:
    with only_one(lab.runs), pytest.raises(RoundError, match="another"), only_one(lab.runs):
        pass
    with only_one(lab.runs):
        pass


LOCAL = parse_config('[sandbox]\nkind = "local"\n[harness]\nparts = ["Budget"]\nmax_attempts = 1\n', env={})


def models(config: Config) -> dict[str, Any]:
    return {"model": free([say("done")])}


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
    bench = Bench(lab, "r001", models, progress=lambda outcome: ran.append(outcome.task))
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


def crash(*_: Any) -> Any:
    raise KeyboardInterrupt


def test_a_decision_counts_once_whenever_the_process_ends(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    round = steps(lab, CHANGE, MEASURE, RECIPE)
    go_on(round)
    first = waiting(round)
    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(Lab, "next_version", crash)  # right after the approval
        approve(round)
    found = status(round)
    assert found and not found.waiting
    with pytest.raises(RoundError, match="no proposal waits"):
        go_on(round, Decision(first, False, "Bob", "I changed my mind."))
    found = go_on(round)
    assert found.waiting and found.waiting["what"] == "a new recipe"
    [decision] = found.state["decisions"]
    assert (decision["proposal"], decision["approved"], decision["by"]) == (first, True, "Ada")


def test_a_decision_for_another_proposal_decides_nothing(lab: Lab) -> None:
    other = call("propose_change", changed="Another rule.", why="It is shorter.", agents_md="# lumen\n- Test.\n")
    round = steps(lab, CHANGE, other)
    go_on(round)
    first = waiting(round)
    reject(round, "Say it shorter.")
    with pytest.raises(RoundError, match=f"the proposal that waits is {waiting(round)}, not {first}"):
        go_on(round, Decision(first, True, "Ada"))
    found = status(round)
    assert found and found.waiting and len(found.state["decisions"]) == 1


@pytest.mark.parametrize("file", ["harness.toml", "AGENTS.md", None])
@pytest.mark.parametrize("stops", [False, True])
def test_a_version_is_written_whole_after_a_crash(
    lab: Lab, monkeypatch: pytest.MonkeyPatch, file: str | None, stops: bool
) -> None:
    round = steps(lab, CHANGE, MEASURE, RECIPE)
    go_on(round)
    replace = Lab.replace

    def crash_at(lab: Lab, path: Path, text: str) -> None:
        if path.name == file:
            raise KeyboardInterrupt
        replace(lab, path, text)

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(Lab, "replace", crash_at)
        if not file:  # before the folder is complete
            patch.setattr(Path, "rename", crash)
        approve(round)
    assert lab.newest_version() == ("v002" if file else "v001")
    assert lab.rules.read_text() == "# lumen\n"
    found = status(round)
    assert found and found.state["verdict"] and not found.state["written"]
    bench = cast(FakeBench, round.bench)
    ran = len(bench.measured)
    if stops:
        stop(round)
        assert record(lab)["written"] and record(lab)["ended"] == "stopped by a person"
    else:
        go_on(round)
    assert lab.version_in_use() == "v002" and lab.rules.read_text() == "# lumen\n" + RULE
    assert {path.name for path in (lab.root / "versions/v002").iterdir()} == set(FILES)
    assert len(bench.measured) == ran
    assert not [path for path in files(lab) if path.endswith(".new")]


def test_a_stop_carries_out_the_approval_of_a_recipe(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    round = steps(lab, CHANGE, MEASURE, RECIPE)
    go_on(round)
    approve(round)
    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(Lab, "replace", crash)
        approve(round)
    assert not (lab.root / "recipes/r002.md").exists()
    stop(round)
    assert lab.newest_recipe().stem == "r002" and record(lab)["new_recipe"]["name"] == "r002"
    assert record(lab)["ended"] == "finished"


def test_a_round_whose_files_were_changed_before_the_write_can_be_stopped(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    round = steps(lab, CHANGE, MEASURE)
    go_on(round)
    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(Lab, "write_version", crash)
        approve(round)
    lab.rules.write_text("# mine\n")
    stop(round)
    assert lab.rules.read_text() == "# mine\n" and lab.newest_version() == "v001"
    assert not record(lab)["written"] and "because AGENTS.md was changed by hand" in record(lab)["ended"]


def test_a_stop_writes_a_kept_version_after_a_crash_between_two_steps(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    round = steps(lab, CHANGE, MEASURE)
    go_on(round)
    put = SqliteSaver.put

    def crash_after_the_verdict(self: SqliteSaver, config: Any, checkpoint: Any, *rest: Any) -> Any:
        if checkpoint["channel_values"].get("verdict"):
            raise KeyboardInterrupt  # the result of the step is saved, the step itself is not
        return put(self, config, checkpoint, *rest)

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(SqliteSaver, "put", crash_after_the_verdict)
        approve(round)
    found = status(round)
    assert found and found.state["verdict"] and lab.newest_version() == "v001"
    stop(round)
    assert record(lab)["written"] and lab.version_in_use() == "v002"


def test_a_stop_during_the_write_leaves_a_file_changed_by_hand_and_says_so(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = SETTINGS.replace("max_steps = 25", "max_steps = 30")
    both = call(
        "propose_change",
        changed="A rule and more steps.",
        why="Two runs ended early.",
        agents_md="# lumen\n" + RULE,
        harness_toml=settings,
    )
    round = steps(lab, both, MEASURE)
    go_on(round)
    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(Lab, "replace", crash)  # versions/v002 is there, and nothing else
        approve(round)
    lab.rules.write_text("# mine\n")
    ended = stop(round).state["ended"]
    assert lab.rules.read_text() == "# mine\n" and lab.settings.read_text() == settings
    assert lab.version_in_use() == "v002 with changes by hand"
    assert record(lab)["written"] and record(lab)["ended"] == ended
    assert "v002 is in versions/, but AGENTS.md was changed by hand and stays as it is" in ended


def test_a_recipe_made_while_the_proposal_waited_is_not_overwritten(lab: Lab) -> None:
    round = steps(lab, CHANGE, MEASURE, RECIPE)
    go_on(round)
    approve(round)
    other = lab.root / "recipes/r002.md"
    other.write_text("# mine\n")
    for go in (approve, go_on, stop):
        with pytest.raises(RoundError, match=r"r002\.md is there already with other content; move it away"):
            go(round)
    assert other.read_text() == "# mine\n" and not lab.records.exists()
    other.unlink()
    assert go_on(round).state["ended"] == "finished" and other.read_text().startswith("# Recipe 2")


def test_a_version_made_after_the_approval_is_not_taken_for_the_approved_one(lab: Lab) -> None:
    round = steps(lab, CHANGE, ModelError("no answer"), MEASURE, RECIPE)
    go_on(round)
    with pytest.raises(ModelError):
        approve(round)
    other = lab.root / "versions/v002"
    shutil.copytree(lab.root / "versions/v001", other)
    before = files(lab)
    for go in (go_on, stop):
        with pytest.raises(RoundError, match="v002 is there already with other content; move it away"):
            go(round)
    assert files(lab) == before
    shutil.rmtree(other)
    go_on(round)
    assert lab.version_in_use() == "v002"


def test_half_of_a_surrogate_pair_does_not_end_the_round(lab: Lab) -> None:
    odd = AIMessage(
        "\ud83d", tool_calls=[{"name": "read_results", "args": {"about": "\ud83d", "\ud83d": 1}, "id": "1"}]
    )
    embedded = AIMessage('{"name": "read_results", "arguments": {"about": "\\ud83d"}}')
    assert go_on(steps(lab, odd, embedded, CHANGE)).waiting


def test_a_url_that_may_hold_a_key_starts_no_round(lab: Lab) -> None:
    lab.settings.write_text('[models.judge]\nbase_url = "https://example.com/sesame/v1"\n')
    round = steps(lab, CHANGE)
    with pytest.raises(RoundError, match=r"models\.judge\.base_url: may only have") as refused:
        go_on(round)
    assert "sesame" not in str(refused.value) and status(round) is None
    assert not cast(FakeBench, round.bench).measured


def test_a_record_holds_no_secret(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOME_API_KEY", "sesame-open")
    round = steps(lab, CHANGE, CHANGE)
    go_on(round)
    reject(round, "Never use sesame-open.")
    stop(round)
    assert record(lab)["decisions"][0]["reason"] == "Never use [redacted]."


def test_a_round_is_numbered_after_the_highest_record(lab: Lab) -> None:
    lab.write_record("r001", {})
    lab.write_record("r003", {})
    assert lab.round_folder().name == "r004"
    with pytest.raises(RoundError, match="never overwritten"):
        lab.write_record("r003", {"round": "another"})
    assert record(lab, "r003") == {}


@pytest.mark.parametrize("name", ["harness.toml", "AGENTS.md"])
def test_files_that_differ_from_the_newest_version_are_named_so(lab: Lab, name: str) -> None:
    path = lab.settings if name == "harness.toml" else lab.rules
    path.write_text(path.read_text() + "# by hand\n")
    round = steps(lab, CHANGE, MEASURE, RECIPE)
    assert go_on(round).state["version"] == "v001 with changes by hand"
    approve(round)
    assert 'based_on = "v001 with changes by hand"' in (lab.root / "versions/v002/version.toml").read_text()
    approve(round)
    assert record(lab)["version"] == "v001 with changes by hand"
    assert lab.version_in_use() == "v002"


def test_a_missing_key_shows_before_anything_is_measured(lab: Lab) -> None:
    for role in ("model", "bench"):
        round = steps(lab, CHANGE)

        def missing(config: Config) -> Any:
            raise MissingKeyError("set SOME_KEY")

        if role == "model":
            round.model = missing
        else:
            round.bench.models = missing  # type: ignore[misc]
        with pytest.raises(MissingKeyError):
            go_on(round)
        assert not cast(FakeBench, round.bench).measured


def graded(monkeypatch: pytest.MonkeyPatch, *grades: str) -> list[str]:
    """Replaces the agent's runs: each gets the next grade. Returns the tasks that ran."""
    ran: list[str] = []
    left = iter(grades)

    def run_eval(*_: Any, tasks: list[str], progress: Callable[[Outcome], None], **__: Any) -> None:
        for task in tasks:
            ran.append(task)
            progress(Outcome("version", task, "research", True, "", 1, 60, grade=next(left)))

    monkeypatch.setattr("harness.rounds.run_eval", run_eval)
    return ran


def test_an_answer_that_was_not_graded_is_measured_again(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    ran = graded(monkeypatch, UNGRADED, UNGRADED, UNGRADED, "B")
    bench = Bench(lab, "r001", models)
    assert [o.grade for o in bench.measure("v001", LOCAL, "", "eval", 1)] == [UNGRADED]
    assert len(ran) == 2  # once more, and then the verdict has to do without
    assert [o.grade for o in bench.measure("v001", LOCAL, "", "eval", 1)] == ["B"]
    assert len(ran) == 4
    bench.measure("v001", LOCAL, "", "eval", 1)
    assert len(ran) == 4


def test_a_measurement_that_was_cut_short_is_made_again(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    ran = graded(monkeypatch, "A", "B")
    bench = Bench(lab, "r001", models)
    bench.measure("v001", LOCAL, "", "eval", 1)
    [file] = lab.runs.glob("measured/*/eval-1/outcomes.jsonl")
    file.write_text(file.read_text().rstrip()[:-20])
    for _ in range(2):
        assert [o.grade for o in bench.measure("v001", LOCAL, "", "eval", 1)] == ["B"]
    assert len(ran) == 2


def test_a_run_during_which_the_tasks_changed_does_not_count(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    ran = graded(monkeypatch, "A", "A")
    bench = Bench(lab, "r001", models)
    bench.measure("v001", LOCAL, "", "eval", 1)
    grader = lab.suite.root / "graders/chunk.py"
    before = grader.read_text()
    grader.write_text(before + "\n")
    with pytest.raises(RoundError, match="were changed during a run"):
        bench.measure("v001", LOCAL, "", "held-out", 1)
    assert not Bench(lab, "r001", models).found(LOCAL, "", "held-out", 1)
    grader.write_text(before)
    assert not bench.found(LOCAL, "", "held-out", 1) and len(bench.found(LOCAL, "", "eval", 1)) == 1
    assert ran == ["chunk", "secret"]


class Worker(ScriptedModel):
    """Solves the task only if the rules it reads have `RULE`."""

    def __init__(self) -> None:
        super().__init__([])
        self.free = True

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        reply = say("done")
        if RULE.strip() in str(messages) and not isinstance(messages[-1], ToolMessage):
            [code, _] = tomllib.loads((ROOT / "practice/easy/solutions/chunk.toml").read_text())["edit"]
            old = (ROOT / "practice/easy/workspace" / code["file"]).read_text()
            reply = call("write_file", path=code["file"], content=old + code["new"])
        return ChatResult(generations=[ChatGeneration(message=reply)])


def test_a_whole_round_with_real_runs(lab: Lab) -> None:
    settings = '[sandbox]\nkind = "local"\n[harness]\nparts = ["Guides", "Budget"]\nmax_attempts = 1\nmax_steps = 4\n'
    for path in (lab.settings, lab.root / "versions/v001/harness.toml"):
        path.write_text(settings)
    with_real_graders(lab)
    ran: list[str] = []
    bench = Bench(lab, "r001", lambda _: {"model": Worker()}, progress=lambda outcome: ran.append(outcome.task))
    round = steps(lab, CHANGE, MEASURE, RECIPE, bench=bench)
    go_on(round)
    assert ran == ["chunk", "secret", "secret"]
    approve(round)
    assert "v002 was kept" in answers(round)[1] and "pass_rate: 0% to 100%" in answers(round)[1]
    approve(round)
    assert record(lab)["ended"] == "finished" and lab.version_in_use() == "v002"
    assert len(ran) == 6
    again = Bench(lab, "r002", lambda _: {"model": Worker()}, progress=lambda outcome: ran.append(outcome.task))
    go_on(steps(lab, call("propose_change", changed="A new rule.", why="It is short.", agents_md="# x\n"), bench=again))
    assert len(ran) == 6  # the version that was kept is measured already


@pytest.fixture
def improve(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> Callable[..., int]:
    model = free([CHANGE, CHANGE, MEASURE, RECIPE])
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
    assert improve("--approve", "12345678") == 1
    first = waiting(steps(lab))
    assert f"the proposal that waits is {first}, not 12345678" in capsys.readouterr().err
    assert f"--approve {first}" in out
    assert improve("--reject", first, "Say it shorter.") == 0
    assert improve("--status") == 0
    assert "r001 · started" in capsys.readouterr().out
    assert improve("--approve", waiting(steps(lab))) == 0
    out = capsys.readouterr().out
    assert "v002 was kept: pass_rate: 60% to 80%" in out and "with v001 · recipe r001" in out
    assert "in use" not in out  # that was v001 when the round began, and is v002 now
    assert improve("--stop") == 0
    assert "r001 is over: stopped by a person" in capsys.readouterr().out
    assert improve("--stop") == 1
    assert "there is no round in progress" in capsys.readouterr().err


def test_a_rejection_needs_a_reason(improve: Callable[..., int], capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        improve("--reject", "12345678", " ")
    assert "say why" in capsys.readouterr().err


@pytest.mark.parametrize("known", [True, False])
def test_a_decision_names_the_person_as_git_knows_them(lab: Lab, monkeypatch: pytest.MonkeyPatch, known: bool) -> None:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setattr("getpass.getuser", lambda: "ada-login")
    git(lab.root, "init", "-q")
    if known:
        git(lab.root, "config", "user.name", "Ada Example")
        git(lab.root, "config", "user.email", "ada@example.com")
    assert cli.person(lab.root) == ("Ada Example" if known else "ada-login")


@pytest.mark.parametrize("problem", [SandboxError("Docker is not running"), ValueError("no such split")])
def test_a_problem_while_measuring_ends_with_a_message(
    improve: Callable[..., int],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    problem: Exception,
) -> None:
    monkeypatch.setattr(cli, "Bench", lambda *_: FakeBench(problem=problem))
    assert improve() == 1
    assert f"error: {problem}\nThe round stays where it is" in capsys.readouterr().err


def test_a_damaged_round_ends_with_a_message(
    lab: Lab, improve: Callable[..., int], capsys: pytest.CaptureFixture[str]
) -> None:
    lab.round_folder().mkdir(parents=True)
    (lab.round_folder() / "checkpoint.sqlite").write_text("not a database" * 100)
    assert improve("--status") == 1
    assert "error: " in capsys.readouterr().err


def test_a_wrong_improve_toml_starts_nothing(
    lab: Lab, improve: Callable[..., int], capsys: pytest.CaptureFixture[str]
) -> None:
    (lab.root / "improve.toml").write_text("[round]\n")
    assert improve() == 2
    assert "improve.toml: objectives: Field required" in capsys.readouterr().err
    assert not lab.runs.exists()


@pytest.mark.parametrize("text", ["not = [valid", None])
def test_status_and_stop_need_no_valid_settings(
    lab: Lab, improve: Callable[..., int], capsys: pytest.CaptureFixture[str], text: str | None
) -> None:
    assert improve() == 0
    for path in (lab.settings, lab.root / "improve.toml"):
        path.unlink()
        if text:
            path.write_text(text)
    assert improve() == 2
    assert improve("--status") == 0
    assert "The improver proposes a new version." in capsys.readouterr().out
    assert improve("--stop") == 0
    assert record(lab)["ended"] == "stopped by a person"


def test_a_missing_key_of_the_judge_ends_the_command_before_anything_is_measured(
    lab: Lab, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "Lab", lambda: lab)
    monkeypatch.delenv("JUDGE_KEY", raising=False)
    judge = '[models.judge]\nprovider = "anthropic"\nmodel = "a-judge"\napi_key_env = "JUDGE_KEY"\n'
    lab.settings.write_text(f"{SETTINGS}\n{judge}[prices.a-judge]\ninput = 1\noutput = 1\n")
    ran = graded(monkeypatch)
    assert cli.main(["improve"]) == 1
    assert "JUDGE_KEY" in capsys.readouterr().err and not ran
