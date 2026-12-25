"""Improving the harness: the rule that keeps a new version or rolls it back. No model has a say in it."""

from dataclasses import dataclass

from harness.fence import ImproveSettings
from harness.results import MEASURES, Outcome, average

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
    tolerance in none.
    """
    if not after or {o.task for o in before} != {o.task for o in after}:
        raise ValueError("two versions can only be compared on the same tasks")
    objectives, noise, tolerance = (
        table.model_dump() for table in (settings.objectives, settings.noise, settings.tolerance)
    )
    against: list[str] = []
    better: list[str] = []
    notes: list[str] = []
    for name, measure in RULED.items():
        old, new = average(before, measure), average(after, measure)
        if new is None:
            (notes if old is None else against).append(f"{name}: not known for the new version")
            continue
        show = MEASURES[measure].show
        if name in objectives and new < objectives[name]:
            against.append(f"{name}: {show(new)} is below the objective of {show(objectives[name])}")
        if old is None:
            notes.append(f"{name}: not known for the version in use")
            continue
        change = f"{name}: {show(old)} to {show(new)}"
        gain = round(old - new if name in LESS_IS_BETTER else new - old, 9)  # 0.65 - 0.6 is a bit more than 0.05
        if gain > noise[name]:
            better.append(f"{change}, better by more than the noise ({show(noise[name])})")
        if gain < -tolerance[name]:
            against.append(f"{change}, worse by more than the tolerance ({show(tolerance[name])})")
    if not better:
        against.append("no measure is better by more than its noise")
    return Verdict(not against, [*against, *better, *notes])
