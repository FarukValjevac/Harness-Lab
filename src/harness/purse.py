"""The spending limit of a round, in dollars or, for local models, in minutes."""

from dataclasses import dataclass
from pathlib import Path

from harness.config import Config
from harness.fence import Round
from harness.rounds import CONFIGURATION, Lab, Measured, RoundError, measured
from harness.trace import read_trace


class TooExpensive(Exception):
    """What does not fit into the round's limit, in a sentence."""


@dataclass(frozen=True)
class Cost:
    """Of one part of a round. The minutes of runs at the same time add up."""

    dollars: float | None = 0.0
    """None: the cost of at least one call is not known."""
    minutes: float = 0.0

    def __add__(self, other: "Cost") -> "Cost":
        known = self.dollars is not None and other.dollars is not None
        return Cost((self.dollars or 0) + (other.dollars or 0) if known else None, self.minutes + other.minutes)


@dataclass(frozen=True)
class Purse:
    """What a round may spend and has spent, read from the traces: these also have what a stopped run cost."""

    lab: Lab
    limits: Round

    def spent(self) -> dict[str, Cost]:
        """By part of the round."""
        folder = self.lab.round_folder()
        spent = {"improver": cost(folder / "trace.jsonl")[0], "evaluations": Cost(), "judge": Cost()}
        # never deeper: the workspace of a run is next to its trace, with files of the agent in it
        for trace in self.lab.runs.glob(f"measured/*/*/{folder.name}-*/{CONFIGURATION}/*/trace.jsonl"):
            run, judge = cost(trace)
            spent["evaluations"] += run
            spent["judge"] += judge
        return spent

    def left(self) -> float:
        """In the unit of the limit."""
        total = sum(self.spent().values(), Cost())
        if self.limits.minutes_limit is not None:
            return self.limits.minutes_limit - total.minutes
        assert self.limits.spending_limit_usd is not None
        if total.dollars is None:
            raise RoundError(
                "the cost of a model call is not known, so spending_limit_usd cannot be kept. Give each hosted model "
                "a price in harness.toml and end this round with --stop, or set minutes_limit instead"
            )
        return self.limits.spending_limit_usd - total.dollars

    def show(self, amount: float) -> str:
        return f"${amount:.2f}" if self.limits.minutes_limit is None else f"{amount:.0f} minutes"

    def check(self) -> None:
        if (left := self.left()) <= 0:
            raise TooExpensive(f"the round's limit is used up ({self.show(-left)} over)")

    def estimate(self, config: Config, runs: int) -> float | None:
        """What so many runs would cost at the highest cost per task seen. None: nothing was measured so far."""
        per_model: dict[str, list[float]] = {}
        for file in self.lab.runs.glob("measured/*/*/outcomes.jsonl"):
            for found in measured(file.parent):
                if (paid := self._paid(found, config)) is not None:
                    per_model.setdefault(found.model, []).append(paid)
        # with no runs of this model yet, those of any other one, at this one's price
        seen = per_model.get(config.model().model) or [paid for found in per_model.values() for paid in found]
        return runs * max(seen) if seen else None

    def _paid(self, found: Measured, config: Config) -> float | None:
        """For one task, in the unit of the limit and at the prices of this configuration's worker."""
        outcome = found.outcome
        if self.limits.minutes_limit is not None:
            return outcome.seconds / 60
        if outcome.dollars is None or outcome.judge_dollars is None:
            return None
        return outcome.dollars * price_ratio(config, found.model) + outcome.judge_dollars

    def fits(self, config: Config, runs: int) -> None:
        """Raises unless so many runs fit into what is left."""
        self.check()
        estimate, left = self.estimate(config, runs), self.left()
        if runs and estimate is not None and estimate > left:
            raise TooExpensive(
                f"{runs} runs would cost about {self.show(estimate)}, and the round has {self.show(left)} left"
            )


def price_ratio(config: Config, seen: str) -> float:
    """How much more a token of this configuration's worker costs than one of the model seen, at most."""
    new, old = config.prices.get(config.model().model), config.prices.get(seen)
    if config.model().model == seen or not new or not old:
        return 1.0
    pairs = ((new.input, old.input), (new.output, old.output))
    return max((now / before for now, before in pairs if before), default=1.0)


def cost(trace: Path) -> tuple[Cost, Cost]:
    """What a traced run cost: the run itself, and the judge."""
    parts = {False: Cost(), True: Cost()}
    clock = 0.0
    for record in read_trace(trace) if trace.exists() else []:
        judge = record["event"] == "judge"
        call = record.get("call")
        seconds = record.get("seconds", max(0.0, record["elapsed_s"] - clock))
        clock = record["elapsed_s"]
        parts[judge] += Cost(call["cost"] if call else 0.0, seconds / 60)
    return parts[False], parts[True]
