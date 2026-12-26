"""The spending limit of a round, in dollars or, for local models, in minutes."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import get_args

from harness.config import Config, Price, Role
from harness.fence import Round
from harness.results import Outcome
from harness.rounds import CONFIGURATION, SESSION_ROLES, Lab, Measured, RoundError, is_json, measured, session_models

REPORTS_COST = {"ollama", "openrouter"}
"""Providers whose calls are free, or that say what each one cost."""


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


def spent(lab: Lab, folder: Path | None = None) -> dict[str, Cost]:
    """What the round in progress, or the one in `folder`, spent by part, from its traces.

    These also have what a stopped run cost.
    """
    folder = folder or lab.round_folder()
    parts = {"improver": cost(folder / "trace.jsonl", None)[0], "evaluations": Cost(), "judge": Cost()}
    coders = [cost(trace, None)[0] for trace in folder.glob("coder-*/trace.jsonl")]
    if coders:
        parts["coder"] = sum(coders, Cost())
    for split in lab.runs.glob("measured/*/*"):
        seconds = {found.folder: found.outcome.seconds for found in measured(split)}
        # never deeper: the workspace of a run is next to its trace, with files of the agent in it
        for trace in split.glob(f"{folder.name}-*/{CONFIGURATION}/*/trace.jsonl"):
            run, judge = cost(trace, seconds.get(trace.parent))
            parts["evaluations"] += run
            parts["judge"] += judge
    return parts


@dataclass(frozen=True)
class Purse:
    """What a round may still spend. An amount is in the unit of its limit."""

    lab: Lab
    limits: Round

    def left(self) -> float:
        total = sum(spent(self.lab).values(), Cost())
        if self.limits.minutes_limit is not None:
            return self.limits.minutes_limit - total.minutes
        assert self.limits.spending_limit_usd is not None
        if total.dollars is None:
            raise RoundError(
                "the cost of a model call is not known, so spending_limit_usd cannot be kept; end this round with "
                "--stop, and set minutes_limit instead or use models with a price in harness.toml"
            )
        return self.limits.spending_limit_usd - total.dollars

    def show(self, amount: float) -> str:
        return f"${amount:.2f}" if self.limits.minutes_limit is None else f"{amount:.0f} minutes"

    def check(self) -> None:
        if (left := self.left()) <= 0:
            raise TooExpensive(f"the round's limit is used up ({self.show(-left)} over)")

    def fits(self, config: Config, runs: int) -> None:
        """Raises unless so many runs fit into what is left."""
        if not runs:
            return
        self.check()
        estimate, left = self.estimate(config, runs), self.left()
        if estimate is not None and estimate > left:
            raise TooExpensive(
                f"{runs} runs would cost about {self.show(estimate)}, and the round has {self.show(left)} left"
            )

    def estimate(self, config: Config, runs: int, split: str = "*") -> float | None:
        """What so many runs would cost at the highest cost per task seen. None: there is nothing to go by."""
        files = self.lab.runs.glob(f"measured/*/{split}-*/outcomes.jsonl")
        seen = [found for file in files for found in measured(file.parent)]
        same = [found for found in seen if found.models == session_models(config)]
        # with no runs of these models yet, those of other ones, at the price of these
        paid = [amount for found in same or seen if (amount := self._paid(found, config)) is not None]
        return runs * max(paid) if paid else None

    def _paid(self, found: Measured, config: Config) -> float | None:
        """For one task, with the models of this configuration."""
        outcome = found.outcome
        if self.limits.minutes_limit is not None:
            return outcome.seconds / 60
        dollars = at_new_prices(outcome, found.models, config)
        return None if dollars is None or outcome.judge_dollars is None else dollars + outcome.judge_dollars


def at_new_prices(outcome: Outcome, models: dict[str, str], config: Config) -> float | None:
    """What a run that was made with `models` would at most have cost with those of the configuration."""
    new, used = session_models(config), [config.model(role) for role in SESSION_ROLES]
    if models == new:
        return outcome.dollars
    ratios = [price_ratio(config, models[role], new[role]) for role in new]
    if outcome.dollars and None not in ratios:
        return outcome.dollars * max(ratio for ratio in ratios if ratio is not None)
    free = Price(input=0, output=0)
    prices = [config.prices.get(role.model, free if role.provider == "ollama" else None) for role in used]
    if None in prices or outcome.tokens is None:
        return None
    return outcome.tokens * max(max(token_prices(price)) for price in prices if price) / 1_000_000


def token_prices(price: Price) -> tuple[float, float, float, float]:
    """Of an input token, an output token, and one read from or written to the cache."""
    read, write = price.cache_read, price.cache_write
    return price.input, price.output, price.input if read is None else read, price.input if write is None else write


def price_ratio(config: Config, old: str, new: str) -> float | None:
    """How much more a token of the new model costs, at most. None: a price is missing, or was 0."""
    if old == new:
        return 1.0
    before, now = config.prices.get(old), config.prices.get(new)
    if not before or not now or not all(token_prices(before)):
        return None
    return max(after / was for was, after in zip(token_prices(before), token_prices(now), strict=True))


def unpriced(config: Config) -> list[str]:
    """The models that a round uses whose cost nobody would know."""
    used = [config.model(role) for role in get_args(Role)]
    return sorted({m.model for m in used if m.provider not in REPORTS_COST and m.model not in config.prices})


def cost(trace: Path, seconds: float | None) -> tuple[Cost, Cost]:
    """What a traced run cost: the run itself, and the judge.

    `seconds` is how long the run took with its grading, if it ended; the trace has no event for the end of that.
    """
    dollars: dict[bool, float | None] = {False: 0.0, True: 0.0}
    clock, thinking = {False: 0.0, True: 0.0}, 0.0
    # a line may be cut short: by a stop, or because another worker writes it at this moment
    lines = trace.read_text(errors="replace").split("\n") if trace.exists() else []
    for record in (json.loads(line) for line in lines if is_json(line)):
        judge = record["event"] == "judge"
        if call := record.get("call"):
            known, paid = dollars[judge], call["cost"]
            dollars[judge] = None if known is None or paid is None else known + paid
        clock[judge] = record["elapsed_s"]
        thinking += record.get("seconds", 0)  # of the improver, whose clock starts anew with every event
    run = clock[False] + thinking if seconds is None else seconds
    return Cost(dollars[False], run / 60), Cost(dollars[True], max(0.0, clock[True] - run) / 60)
