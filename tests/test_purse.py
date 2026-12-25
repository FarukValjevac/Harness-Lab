import json
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage
from scripted import ScriptedModel, call, say, used
from test_rounds import CHANGE, MEASURE, RECIPE, FakeBench, approve, lab, sent, steps

from harness.config import Config, parse_config
from harness.fence import Round
from harness.improve import go_on, stop
from harness.purse import Cost, Purse, TooExpensive, cost
from harness.rounds import Bench, Lab, RoundError
from harness.trace import Tracer

__all__ = ["lab"]  # the fixture

DOLLARS = Round(spending_limit_usd=1.0, workers=1, allowed_models=[])
MINUTES = Round(minutes_limit=60, workers=1, allowed_models=[])


def config(model: str = "small", prices: str = "") -> Config:
    return parse_config(f'[models.worker]\nmodel = "{model}"\n{prices}', env={})


def ran(
    lab: Lab, task: str, dollars: float | None, model: str = "small", judge: float = 0.0, minutes: float = 1
) -> None:
    """A run in the round in progress, as `Bench` and the eval leave it."""
    split = lab.runs / f"measured/{model}/eval-1"
    place = f"{lab.round_folder().name}-1/version/{task}"
    folder = split / place
    folder.mkdir(parents=True)
    records = [
        {"event": "model", "elapsed_s": 60 * minutes, "call": {"cost": dollars}},
        {"event": "judge", "elapsed_s": 60 * minutes + 30, "call": {"cost": judge}},
    ]
    (folder / "trace.jsonl").write_text("\n".join(json.dumps(record) for record in records))
    outcome = {
        "config": "version", "task": task, "kind": "code", "passed": True, "detail": "", "steps": 1,
        "seconds": 60 * minutes, "dollars": dollars, "judge_dollars": judge,
    }  # fmt: skip
    with (split / "outcomes.jsonl").open("a") as file:
        file.write("\n" + json.dumps({"folder": place, "model": model, "outcome": outcome}))


def test_spending_is_counted_by_part_and_for_this_round_only(lab: Lab) -> None:
    ran(lab, "a", 0.2, judge=0.01)
    ran(lab, "b", 0.3, judge=0.02, minutes=2)
    Tracer(lab.round_folder()).emit("model", {"call": {"cost": 0.05}, "seconds": 60})
    planted = lab.runs / "measured/small/eval-1/r001-1/version/a/workspace/trace.jsonl"
    planted.parent.mkdir()
    planted.write_text('{"event": "model", "elapsed_s": 0, "call": {"cost": -100}}')
    spent = Purse(lab, DOLLARS).spent()
    assert {part: (round(cost.dollars or 0, 4), round(cost.minutes, 4)) for part, cost in spent.items()} == {
        "improver": (0.05, 1),
        "evaluations": (0.5, 3),
        "judge": (0.03, 1),
    }
    assert Purse(lab, DOLLARS).left() == pytest.approx(0.42)
    assert Purse(lab, MINUTES).left() == pytest.approx(55)
    lab.write_record("r001", {})
    assert Purse(lab, DOLLARS).left() == 1.0


def test_an_unknown_cost_stops_a_round_with_a_limit_in_dollars(lab: Lab) -> None:
    ran(lab, "a", None)
    with pytest.raises(RoundError, match="the cost of a model call is not known"):
        Purse(lab, DOLLARS).check()
    Purse(lab, MINUTES).check()


def test_an_estimate_takes_the_highest_cost_per_task_seen(lab: Lab) -> None:
    purse = Purse(lab, DOLLARS)
    assert purse.estimate(config(), 10) is None
    ran(lab, "a", 0.01, judge=0.01)
    ran(lab, "b", 0.03, judge=0.01, minutes=3)
    assert purse.estimate(config(), 10) == pytest.approx(0.4)
    assert Purse(lab, MINUTES).estimate(config(), 10) == pytest.approx(30)


def test_an_estimate_for_a_new_model_is_scaled_by_price(lab: Lab) -> None:
    ran(lab, "a", 0.03, judge=0.01)
    prices = "[prices.small]\ninput = 1\noutput = 5\n[prices.big]\ninput = 3\noutput = 20\n"
    assert Purse(lab, DOLLARS).estimate(config("big", prices), 1) == pytest.approx(4 * 0.03 + 0.01)
    ran(lab, "a", 0.05, model="big")
    assert Purse(lab, DOLLARS).estimate(config("big", prices), 1) == pytest.approx(0.05)


def test_an_evaluation_that_does_not_fit_is_refused(lab: Lab) -> None:
    ran(lab, "a", 0.1)
    purse = Purse(lab, DOLLARS)
    purse.fits(config(), 9)
    with pytest.raises(TooExpensive, match=r"10 runs would cost about \$1\.00, and the round has \$0\.90 left"):
        purse.fits(config(), 10)
    ran(lab, "b", 0.95)
    with pytest.raises(TooExpensive, match="the round's limit is used up"):
        purse.fits(config(), 0)


def test_a_version_that_the_round_cannot_afford_is_rolled_back(lab: Lab) -> None:
    before = lab.rules.read_text()
    ran(lab, "a", 0.5, model="harness-coder")  # of the 5 dollars in improve.toml
    bench = FakeBench(left=5)
    round = steps(lab, CHANGE, MEASURE, RECIPE, bench=bench)
    go_on(round)
    found = approve(round)
    assert found.state["verdict"] == {
        "kept": False,
        "reasons": ["it could not be measured: 10 runs would cost about $5.00, and the round has $4.50 left"],
    }
    assert found.waiting and found.waiting["what"] == "a new recipe"
    assert not any("v002" in name for name in bench.measured)
    assert lab.rules.read_text() == before and lab.newest_version() == "v001"
    approve(round)
    record = json.loads((lab.records / "r001.json").read_text())
    assert record["spent"]["evaluations"] == {"dollars": 0.5, "minutes": 1.0}
    assert record["spent"].keys() == {"improver", "evaluations", "judge"}


def test_a_round_ends_when_its_limit_is_used_up(lab: Lab) -> None:
    round = steps(lab, call("read_results", about="scores"), CHANGE)
    ran(lab, "a", 4.0)
    round.show = lambda event, _: ran(lab, "b", 2.0) if event == "tool" else None
    found = go_on(round)
    assert len(sent(round)) == 1
    assert found.state["ended"].startswith("stopped: the round's limit is used up")
    assert (lab.records / "r001.json").exists()


def test_the_improver_knows_what_is_left(lab: Lab) -> None:
    ran(lab, "a", 0.5, model="harness-coder")
    round = steps(lab, call("read_results", about="scores"), CHANGE)
    go_on(round)
    assert "Left of the round's limit: $4.50. Measuring a new version: about $1.50" in str(sent(round)[1])


def test_the_limit_stops_a_running_evaluation(lab: Lab) -> None:
    (lab.suite.root / "splits.toml").write_text('eval = ["chunk", "secret"]\nheld-out = []\ntiny = []\n')
    ran_tasks: list[str] = []
    prices = "[prices.fake]\ninput = 1000000\noutput = 0\n"
    settings = parse_config(f'[sandbox]\nkind = "local"\n[harness]\nparts = ["Budget"]\n{prices}', env={})
    bench = Bench(
        lab,
        "r001",
        lambda _: {"model": ScriptedModel([used(say("done"), 2, 1)] * 2)},
        progress=lambda outcome: ran_tasks.append(outcome.task),
    )
    with pytest.raises(TooExpensive, match=r"used up \(\$1\.00 over\)"):
        bench.measure("v001", settings, "", "eval", 1, Purse(lab, DOLLARS).check)
    assert ran_tasks == ["chunk"] and bench.missing(settings, "", "eval", 1) == 1


def test_a_trace_without_calls_costs_nothing(tmp_path: Path) -> None:
    assert cost(tmp_path / "trace.jsonl") == (Cost(), Cost())


def test_a_stopped_round_records_what_it_spent(lab: Lab) -> None:
    round = steps(lab, used(AIMessage(""), 10), CHANGE)
    go_on(round)
    ran(lab, "a", 0.25)
    stop(round)
    assert json.loads((lab.records / "r001.json").read_text())["spent"]["evaluations"]["dollars"] == 0.25
