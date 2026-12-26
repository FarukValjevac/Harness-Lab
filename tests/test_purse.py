import json
from contextlib import nullcontext
from itertools import count
from pathlib import Path
from types import SimpleNamespace

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from scripted import ScriptedModel, call, say, used
from test_rounds import CHANGE, MEASURE, RECIPE, FakeBench, approve, lab, sent, steps

from harness.config import Config, parse_config
from harness.fence import Round
from harness.improve import go_on, status, stop
from harness.purse import Cost, Purse, TooExpensive, cost, spent
from harness.rounds import Bench, Lab, RoundError
from harness.trace import Tracer

__all__ = ["lab"]  # the fixture

DOLLARS = Round(spending_limit_usd=1.0, workers=1, allowed_models=[])
MINUTES = Round(minutes_limit=60, workers=1, allowed_models=[])


def config(model: str = "small", prices: str = "") -> Config:
    return parse_config(f'[models.worker]\nmodel = "{model}"\n{prices}', env={})


def ran(
    lab: Lab,
    task: str,
    dollars: float | None,
    model: str = "small",
    judge: float = 0,
    minutes: float = 1,
    tokens: int | None = 0,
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
    models = dict.fromkeys(("worker", "reviewer", "screener"), model)
    outcome = {
        "config": "version", "task": task, "kind": "code", "passed": True, "detail": "", "steps": 1,
        "seconds": 60 * minutes, "tokens": tokens, "dollars": dollars, "judge_dollars": judge,
    }  # fmt: skip
    with (split / "outcomes.jsonl").open("a") as file:
        file.write("\n" + json.dumps({"folder": place, "models": models, "outcome": outcome}))


def test_spending_is_counted_by_part_and_for_this_round_only(lab: Lab) -> None:
    ran(lab, "a", 0.2, judge=0.01)
    ran(lab, "b", 0.3, judge=0.02, minutes=2)
    Tracer(lab.round_folder()).emit("model", {"call": {"cost": 0.05}, "seconds": 60})
    planted = lab.runs / "measured/small/eval-1/r001-1/version/a/workspace/trace.jsonl"
    planted.parent.mkdir()
    planted.write_text('{"event": "model", "elapsed_s": 0, "call": {"cost": -100}}')
    assert {part: (round(cost.dollars or 0, 4), round(cost.minutes, 4)) for part, cost in spent(lab).items()} == {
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


@pytest.mark.parametrize(("model", "prices"), [("gift", "[prices.gift]\ninput = 0\noutput = 0\n"), ("unlisted", "")])
def test_without_an_old_price_an_estimate_goes_by_the_tokens(lab: Lab, model: str, prices: str) -> None:
    ran(lab, "a", 0.0, model=model, tokens=10_000)
    new = config("big", prices + "[prices.big]\ninput = 3\noutput = 20\n")
    assert Purse(lab, DOLLARS).estimate(new, 2) == pytest.approx(2 * 10_000 * 20 / 1_000_000)
    ran(lab, "b", 0.0, model=model, tokens=None)
    unknown = parse_config('[models.worker]\nprovider = "anthropic"\nmodel = "no-price"\n', env={})
    assert Purse(lab, DOLLARS).estimate(unknown, 1) is None


def test_an_estimate_counts_a_dearer_reviewer(lab: Lab) -> None:
    ran(lab, "a", 0.02)
    prices = "[prices.small]\ninput = 1\noutput = 5\n[prices.big]\ninput = 15\noutput = 75\n"
    new = config("small", '[models.reviewer]\nmodel = "big"\n' + prices)
    assert Purse(lab, DOLLARS).estimate(new, 1) == pytest.approx(15 * 0.02)


def test_an_estimate_counts_a_paid_reviewer_of_a_free_worker(lab: Lab) -> None:
    ran(lab, "a", 0.0, tokens=500_000)
    text = '[models.reviewer]\nprovider = "anthropic"\nmodel = "big"\n[prices.big]\ninput = 15\noutput = 75\n'
    assert Purse(lab, DOLLARS).estimate(config("small", text), 1) == pytest.approx(37.5)


def test_an_estimate_counts_that_a_model_has_no_cheaper_cache(lab: Lab) -> None:
    ran(lab, "a", 0.01)
    text = "[prices.small]\ninput = 1\noutput = 5\ncache_read = 0.1\n[prices.big]\ninput = 1\noutput = 5\n"
    assert Purse(lab, DOLLARS).estimate(config("big", text), 1) == pytest.approx(0.1)


def test_the_minutes_of_a_run_include_its_grading(lab: Lab) -> None:
    trace = lab.runs / "trace.jsonl"
    trace.parent.mkdir(parents=True)
    trace.write_text('{"event": "model", "elapsed_s": 30}\n{"event": "judge", "elapsed_s": 150, "call": {"cost": 0}}')
    assert cost(trace, 90) == (Cost(0, 1.5), Cost(0, 1.0))
    ran(lab, "a", 0.1, minutes=1)
    [file] = lab.runs.glob("measured/*/*/outcomes.jsonl")
    file.write_text(file.read_text().replace('"seconds": 60', '"seconds": 75'))
    assert spent(lab)["evaluations"].minutes == 1.25


def test_an_event_after_one_that_was_cut_short_counts(lab: Lab) -> None:
    trace = lab.round_folder() / "trace.jsonl"
    trace.parent.mkdir(parents=True)
    trace.write_text('{"event": "model", "elapsed_s": 0, "call": {"co')
    Tracer(lab.round_folder()).emit("model", {"call": {"cost": 2.0}, "seconds": 0})
    assert spent(lab)["improver"].dollars == 2.0


def test_a_trace_line_cut_short_does_not_stop_anything(lab: Lab) -> None:
    round = steps(lab, CHANGE)
    go_on(round)
    ran(lab, "a", 0.25)
    [trace] = lab.runs.glob("measured/*/*/*/*/*/trace.jsonl")
    trace.write_text(trace.read_text()[:-10])
    found = status(round)
    assert found and found.spent["evaluations"].dollars == 0.25
    stop(round)


def test_a_round_in_dollars_needs_every_price(lab: Lab) -> None:
    text = lab.settings.read_text() + '\n[models.improver]\nprovider = "anthropic"\nmodel = "dear"\n'
    lab.settings.write_text(text)
    bench = FakeBench()
    with pytest.raises(RoundError, match=r"needs a price in harness\.toml for dear;"):
        go_on(steps(lab, CHANGE, bench=bench))
    assert not bench.measured
    lab.settings.write_text(text + "[prices.dear]\ninput = 1\noutput = 1\n")
    assert go_on(steps(lab, CHANGE)).waiting


def test_a_baseline_that_does_not_fit_ends_the_round(lab: Lab) -> None:
    ran(lab, "a", 4.0, model="harness-coder")
    bench = FakeBench()
    bench.missing = lambda *_: 1  # type: ignore[method-assign]
    found = go_on(steps(lab, CHANGE, bench=bench))
    assert found.state["ended"].startswith("stopped: the version in use could not be measured")
    assert not bench.measured


def test_the_improvers_minutes_count(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = count(step=60)
    monkeypatch.setattr("harness.improve.time", SimpleNamespace(monotonic=lambda: next(clock)))
    found = go_on(steps(lab, call("read_results", about="scores"), CHANGE))
    assert found.spent["improver"].minutes == pytest.approx(2, abs=0.1)


def test_an_evaluation_that_does_not_fit_is_refused(lab: Lab) -> None:
    ran(lab, "a", 0.1)
    purse = Purse(lab, DOLLARS)
    purse.fits(config(), 9)
    with pytest.raises(TooExpensive, match=r"10 runs would cost about \$1\.00, and the round has \$0\.90 left"):
        purse.fits(config(), 10)
    ran(lab, "b", 0.95)
    with pytest.raises(TooExpensive, match="the round's limit is used up"):
        purse.fits(config(), 1)
    purse.fits(config(), 0)  # everything is measured already


def test_a_version_that_the_round_cannot_afford_is_rolled_back(lab: Lab) -> None:
    before = lab.rules.read_text()
    ran(lab, "a", 0.5, model="harness-coder")  # of the 5 dollars in improve.toml
    bench = FakeBench(left=5)
    round = steps(lab, CHANGE, MEASURE, RECIPE, bench=bench)
    go_on(round)
    found = approve(round)
    assert found.state["verdict"] == {
        "kept": False,
        "reasons": ["it could not be measured within the round's limit"],
    }
    assert found.waiting and found.waiting["what"] == "a new recipe"
    assert not any("v002" in name for name in bench.measured)
    trace = (lab.round_folder() / "trace.jsonl").read_text()
    assert "10 runs would cost about $5.00, and the round has $4.50 left" in trace
    assert "$5.00" not in str(sent(round)[-1])  # it may be the cost of a held-out task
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
    assert found.spent["evaluations"].dollars == 6.0  # also shown once it is over


def test_the_improver_knows_what_is_left(lab: Lab) -> None:
    ran(lab, "a", 0.5, model="harness-coder")
    held_out = lab.runs / "measured/harness-coder/held-out-1"
    held_out.mkdir()
    dearer = (held_out.parent / "eval-1/outcomes.jsonl").read_text().replace('"dollars": 0.5', '"dollars": 0.7')
    (held_out / "outcomes.jsonl").write_text(dearer)
    round = steps(lab, call("read_results", about="scores"), CHANGE)
    go_on(round)
    assert "Left of the round's limit: $4.50. Measuring a new version: about $1.50" in str(sent(round)[1])


DEAR = """[models.worker]
model = "small"
[sandbox]
kind = "local"
[harness]
parts = ["Budget"]
[prices.fake]
input = 1000000
output = 0
[prices.small]
input = 1
output = 1
"""


def test_the_limit_stops_a_running_evaluation(lab: Lab) -> None:
    """Every run costs $2 of the $5."""
    (lab.suite.root / "splits.toml").write_text('eval = ["chunk", "secret"]\nheld-out = ["chunk"]\ntiny = []\n')
    lab.settings.write_text(DEAR)
    seen: list[str] = []

    def models(config: Config) -> dict[str, BaseChatModel | None]:
        return {"model": ScriptedModel([used(say("done"), 2, 1)] * 4)}

    bench = Bench(lab, "r001", models, progress=lambda outcome: seen.append(outcome.task))
    round = steps(lab, bench=bench)
    settings = parse_config(DEAR, env={})
    with pytest.raises(TooExpensive, match=r"used up \(\$1\.00 over\)"):
        bench.measure(
            "v001",
            settings,
            "",
            "eval",
            2,
            Purse(lab, Round(**{**DOLLARS.model_dump(), "spending_limit_usd": 3})).check,
        )
    assert seen == ["chunk", "secret"] and bench.missing(settings, "", "eval", 2) == 2
    found = go_on(round)
    assert found.state["ended"].startswith("stopped: the version in use could not be measured")


def test_a_limit_used_up_by_the_last_run_loses_nothing(lab: Lab) -> None:
    settings = parse_config(DEAR, env={})
    bench = Bench(lab, "r001", lambda _: {"model": ScriptedModel([used(say("done"), 2, 1)])})
    assert len(bench.measure("v001", settings, "", "eval", 1, Purse(lab, DOLLARS).check)) == 1


def test_status_and_stop_need_no_limit(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    """As after an update that wants more paths in the fence."""
    round = steps(lab, CHANGE)
    go_on(round)
    monkeypatch.setattr("harness.fence.MINIMUM", ("a-new-path",))
    assert status(round)
    stop(round)


@pytest.mark.parametrize(("workers", "stopped"), [(1, True), (2, False)])
def test_the_limit_is_checked_only_when_another_run_would_start(lab: Lab, workers: int, stopped: bool) -> None:
    """With two workers the second run is at work already when the first ends."""
    (lab.suite.root / "splits.toml").write_text('eval = ["chunk", "secret"]\nheld-out = []\ntiny = []\n')
    bench = Bench(lab, "r001", lambda _: {"model": ScriptedModel([used(say("done"), 2, 1)] * 2)}, workers)
    with pytest.raises(TooExpensive) if stopped else nullcontext():
        assert len(bench.measure("v001", parse_config(DEAR, env={}), "", "eval", 1, Purse(lab, DOLLARS).check)) == 2


def test_a_trace_without_calls_costs_nothing(tmp_path: Path) -> None:
    assert cost(tmp_path / "trace.jsonl", None) == (Cost(), Cost())


def test_a_stopped_round_records_what_it_spent(lab: Lab) -> None:
    round = steps(lab, used(AIMessage(""), 10), CHANGE)
    go_on(round)
    ran(lab, "a", 0.25)
    stop(round)
    assert json.loads((lab.records / "r001.json").read_text())["spent"]["evaluations"]["dollars"] == 0.25
