"""Improving the harness: the rule that keeps a new version or rolls it back. No model has a say in it."""

from dataclasses import dataclass

from harness.fence import ImproveSettings
from harness.results import MEASURES, UNGRADED, Outcome, average

RULED = {
    "pass_rate": "pass_rate",
    "judge_score": "judge_score",
    "dollars_per_task": "dollars",
    "minutes_per_task": "minutes",
}
"""The measures that `improve.toml` sets limits for, under its names, and what `results.py` calls them."""
LESS_IS_BETTER = {"dollars_per_task", "minutes_per_task"}


@dataclass(frozen=True)
class Verdict:
    kept: bool
    reasons: list[str]
    """A sentence for each thing that decided it, and for each measure that could not be compared."""


def verdict(before: list[Outcome], after: list[Outcome], settings: ImproveSettings) -> Verdict:
    """Whether the version with the runs `after` replaces the one with the runs `before`, all on held-out tasks.

    It has to meet the objectives, get better by more than the noise in at least one measure and worse by more than the
    tolerance in none. What is known for only one of them counts against the new one: nobody can say that it is not worse.
    """
    if not after or {o.task for o in before} != {o.task for o in after}:
        raise ValueError("two versions can only be compared on the same tasks")
    objectives, noise, tolerance = (
        table.model_dump() for table in (settings.objectives, settings.noise, settings.tolerance)
    )
    against: list[str] = []
    better: list[str] = []
    notes: list[str] = []
    if missing := sum(o.grade == UNGRADED for o in [*before, *after]):  # the averages would cover different answers
        against.append(f"judge_score: the judge could not grade {missing} of the answers")
    for name, measure in RULED.items():
        old, new = average(before, measure), average(after, measure)
        if old is None or new is None:
            if (old is None) == (new is None):
                notes.append(f"{name}: measured for neither version")
            else:
                which = "the version in use" if old is None else "the new version"
                against.append(f"{name}: not known for {which}")
            continue
        show = MEASURES[measure].show
        if name in objectives and _rounded(new) < objectives[name]:
            against.append(f"{name}: {show(new)} is below the objective of {show(objectives[name])}")
        change = f"{name}: {show(old)} to {show(new)}"
        gain = _rounded(old - new if name in LESS_IS_BETTER else new - old)
        if gain > noise[name]:
            better.append(f"{change}, better by more than the noise ({show(noise[name])})")
        if gain < -tolerance[name]:
            against.append(f"{change}, worse by more than the tolerance ({show(tolerance[name])})")
    if not better:
        against.append("no measure is better by more than its noise")
    return Verdict(not against, [*against, *better, *notes])


def _rounded(value: float) -> float:
    """Without the last digits of floating-point numbers, in which 0.65 - 0.6 is more than 0.05."""
    return round(value, 9)
