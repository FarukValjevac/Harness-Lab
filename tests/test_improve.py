from dataclasses import replace
from typing import Any

import pytest

from harness.fence import MINIMUM, ImproveSettings
from harness.improve import RULED, verdict
from harness.results import UNGRADED, Outcome

SETTINGS = ImproveSettings.model_validate(
    {
        "objectives": {"pass_rate": 0.5, "judge_score": 2.0},
        "noise": {"pass_rate": 0.05, "judge_score": 0.2, "dollars_per_task": 0.01, "minutes_per_task": 0.5},
        "tolerance": {"pass_rate": 0.1, "judge_score": 0.1, "dollars_per_task": 0.02, "minutes_per_task": 1.0},
        "round": {"spending_limit_usd": 5.0, "workers": 1, "allowed_models": []},
        "fence": {"paths": list(MINIMUM)},
    }
)


def runs(passed: int = 12, **values: Any) -> list[Outcome]:
    """Twenty held-out runs, each of another task, of which some passed."""
    common = {"dollars": 0.1, "judge_score": 2.5, "minutes": 3.0} | values
    minutes = common.pop("minutes")
    return [Outcome("v", f"t{n}", "code", n < passed, "", steps=1, seconds=60 * minutes, **common) for n in range(20)]


@pytest.mark.parametrize(
    ("after", "better"),
    [
        ({"passed": 14}, "pass_rate: 60% to 70%, better by more than the noise (5%)"),
        ({"judge_score": 2.71}, "judge_score: 2.50 to 2.71, better"),
        ({"dollars": 0.08}, "dollars_per_task: $0.1000 to $0.0800, better"),
        ({"minutes": 2.0}, "minutes_per_task: 3.0 min to 2.0 min, better"),
        ({"passed": 14, "dollars": 0.12, "judge_score": 2.4, "minutes": 4.0}, "pass_rate"),
        ({"passed": 10, "minutes": 2.0}, "minutes_per_task"),
    ],
)
def test_a_version_is_kept_when_something_is_better_and_nothing_too_much_worse(
    after: dict[str, Any], better: str
) -> None:
    found = verdict(runs(), runs(**after), SETTINGS)
    assert found.kept and len(found.reasons) == 1
    assert found.reasons[0].startswith(better)


@pytest.mark.parametrize(
    ("after", "reason"),
    [
        ({}, "no measure is better by more than its noise"),
        ({"passed": 13}, "no measure is better by more than its noise"),  # exactly the noise
        ({"dollars": 0.09, "minutes": 2.5, "judge_score": 2.7}, "no measure is better by more than its noise"),
        ({"passed": 14, "dollars": 0.121}, "dollars_per_task: $0.1000 to $0.1210, worse by more than the tolerance"),
        ({"passed": 14, "judge_score": 2.39}, "judge_score: 2.50 to 2.39, worse"),
        ({"passed": 14, "minutes": 4.1}, "minutes_per_task: 3.0 min to 4.1 min, worse"),
        ({"passed": 14, "dollars": None}, "dollars_per_task: not known for the new version"),
    ],
)
def test_a_version_is_rolled_back_and_the_reason_recorded(after: dict[str, Any], reason: str) -> None:
    found = verdict(runs(), runs(**after), SETTINGS)
    assert not found.kept and found.reasons[0].startswith(reason)


def test_a_version_below_an_objective_is_rolled_back_however_much_better_it_is() -> None:
    before = runs(4, judge_score=1.0)
    found = verdict(before, runs(9, judge_score=1.9), SETTINGS)
    assert not found.kept
    assert found.reasons[:2] == [
        "pass_rate: 45% is below the objective of 50%",
        "judge_score: 1.90 is below the objective of 2.00",
    ]
    assert verdict(before, runs(10, judge_score=2.0), SETTINGS).kept


def test_what_neither_version_measured_decides_nothing() -> None:
    found = verdict(runs(judge_score=None), runs(14, judge_score=None), SETTINGS)
    assert found.kept and found.reasons[1:] == ["judge_score: measured for neither version"]


def test_a_measure_known_for_only_one_version_counts_against_the_new_one() -> None:
    found = verdict(runs(dollars=None), runs(14), SETTINGS)
    assert not found.kept and found.reasons[0] == "dollars_per_task: not known for the version in use"


@pytest.mark.parametrize("lost", ["before", "after"])
def test_an_answer_that_the_judge_could_not_grade_is_never_an_improvement(lost: str) -> None:
    versions = {"before": runs(), "after": runs(14)}
    versions[lost][0] = replace(versions[lost][0], judge_score=None, grade=UNGRADED)
    found = verdict(versions["before"], versions["after"], SETTINGS)
    assert not found.kept and found.reasons[0] == "judge_score: the judge could not grade 1 of the answers"


def test_an_objective_that_is_met_exactly_is_met() -> None:
    before = [o for n in range(5) for o in runs(0)]
    after = [replace(o, passed=n % 5 < 4) for n, o in enumerate(sorted(before, key=lambda o: o.task))]
    objectives = SETTINGS.objectives.model_copy(update={"pass_rate": 0.8})
    assert verdict(before, after, SETTINGS.model_copy(update={"objectives": objectives})).kept


def test_repeated_runs_count_as_their_average() -> None:
    assert verdict([*runs(12), *runs(12)], [*runs(14), *runs(15)], SETTINGS).kept
    assert not verdict([*runs(12), *runs(12)], [*runs(14), *runs(12)], SETTINGS).kept


def test_versions_with_other_tasks_are_not_compared() -> None:
    for before, after in ((runs(), runs()[1:]), ([], [])):
        with pytest.raises(ValueError, match="same tasks"):
            verdict(before, after, SETTINGS)


def test_every_measure_with_a_limit_is_compared() -> None:
    assert set(RULED) == set(type(SETTINGS.noise).model_fields)
