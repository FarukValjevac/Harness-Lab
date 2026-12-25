"""A study: the same configurations of the harness under several worker models, to see what each part adds to which."""

import os
import platform
import re
import threading
import tomllib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from harness.config import Config, ModelConfig, Role
from harness.evals import EvalConfig, EvalStopped
from harness.parts.tools import problems
from harness.purse import REPORTS_COST
from harness.results import MEASURES, Outcome, average, free_path, noise, results_table, table, total
from harness.trace import redact, secret_values

FULL = "full"
"""The configuration that the others are compared with."""

NAME = re.compile(r"\w[\w.-]*", re.ASCII)


class StudyModel(ModelConfig):
    """A worker model of `study.toml`: the settings of `[models.worker]`, and how much it can read at once."""

    context_tokens: int | None = None


def load_models(path: Path, names: list[str], config: Config) -> dict[str, Config]:
    """For each name, the settings of harness.toml with that worker model."""
    tables = tomllib.loads(path.read_text()).get("models", {})
    if unknown := [name for name in names if name not in tables]:
        raise ValueError(f"no [models.{unknown[0]}]; it has {', '.join(tables) or 'no models'}")
    if unfit := [name for name in names if not NAME.fullmatch(name)]:
        raise ValueError(f"[models.{unfit[0]!r}]: the name becomes part of file names: use letters, digits, _, . and -")
    found = {}
    for name in names:
        try:
            chosen = StudyModel.model_validate(tables[name])
            worker = ModelConfig.model_validate(chosen.model_dump(exclude={"context_tokens"}))
        except ValidationError as exc:
            raise ValueError(f"[models.{name}]: {'; '.join(problems(exc))}") from exc
        changed: dict[str, Any] = {"models": {**config.models, "worker": worker}}
        if chosen.context_tokens:
            changed["harness"] = config.harness.model_copy(update={"context_tokens": chosen.context_tokens})
        found[name] = config.model_copy(update=changed)
    return found


def unpriced(config: Config, roles: Iterable[Role]) -> list[str]:
    """The models in these roles whose cost nobody would know."""
    used = [config.model(role) for role in roles]
    return sorted({m.model for m in used if m.provider not in REPORTS_COST and m.model not in config.prices})


@dataclass(frozen=True)
class Share:
    """What one run may spend of a study's limit."""

    dollars: float
    ends_run: bool
    """The run stops there. Otherwise its configuration has a lower limit, or no part that keeps one."""


class Limit:
    """What the runs of all models together may cost, the judge included."""

    def __init__(self, dollars: float | None, runs: int, workers: int = 1) -> None:
        self.dollars = dollars
        self.waiting = runs
        """How many have not started yet."""
        self.workers = min(workers, runs)
        self.working: dict[int, Share] = {}
        """Of the runs at work, by their thread."""
        self.spent = 0.0
        self.highest = 0.0
        self.cut_short: list[Outcome] = []
        """Runs that this limit ended. They say nothing about their configuration."""

    def start(self, config: EvalConfig) -> EvalConfig:
        """The configuration for a run that starts now in this thread, with its share of what is left as its limit."""
        self.waiting -= 1
        if self.dollars is None:
            return config
        free = self.dollars - self.spent - sum(share.dollars for share in self.working.values())
        share = free / max(1, self.workers - len(self.working))
        if share <= 0:
            raise self.no_room()
        own = config.harness.max_dollars
        ends_run = "Budget" in config.harness.parts and (own is None or share < own)
        if own is not None and not ends_run:
            share = min(share, own)
        self.working[threading.get_ident()] = Share(share, ends_run)
        if not ends_run:
            return config
        return EvalConfig(config.name, config.harness.model_copy(update={"max_dollars": share}))

    def add(self, outcome: Outcome) -> None:
        """Count this thread's run, and stop the study if those that are at work or start next may not fit."""
        if self.dollars is None:
            return
        share = self.working.pop(threading.get_ident())
        dollars, judge = outcome.dollars, outcome.judge_dollars
        self.spent += (dollars or 0) + (judge or 0)
        self.highest = max(self.highest, (dollars or 0) + (judge or 0))
        if share.ends_run and not outcome.finished and (dollars is None or dollars >= share.dollars):
            self.cut_short.append(outcome)
            raise EvalStopped(f"the limit of ${self.dollars:g} ended a run (${self.spent:.2f} spent)")
        if not self.waiting:
            return
        if dollars is None or judge is None:
            raise EvalStopped("the cost of a model call is not known, so the limit cannot be kept")
        if self.spent + self.highest * min(self.workers, self.waiting + len(self.working)) > self.dollars:
            raise self.no_room()

    def no_room(self) -> EvalStopped:
        return EvalStopped(f"the limit of ${self.dollars:g} has no room for more runs (${self.spent:.2f} spent)")


def complete(outcomes: list[Outcome], tasks: int, repeat: int) -> bool:
    """Whether every task ran as often as it should: a stopped study leaves some out."""
    return len(outcomes) == tasks * repeat


def difference(with_it: list[Outcome], without: list[Outcome], repeat: int) -> str:
    """How many points of the pass rate a part adds, with the noise of that difference."""
    before, after = average(without, "pass_rate"), average(with_it, "pass_rate")
    if before is None or after is None:
        return "–"
    spreads = noise(without, "pass_rate"), noise(with_it, "pass_rate")
    points = f"{100 * (after - before):+.0f}"
    if spreads[0] is None or spreads[1] is None:
        return points
    return f"{points} ± {100 * ((spreads[0] ** 2 + spreads[1] ** 2) / repeat) ** 0.5:.0f}"


def per_passed_task(outcomes: list[Outcome]) -> str:
    dollars, passed = total(outcomes, "dollars"), sum(o.passed for o in outcomes)
    if dollars is None:
        return "unknown"
    return MEASURES["dollars"].show(dollars / passed) if passed else "none passed"


def study_text(
    configs: list[EvalConfig],
    outcomes: dict[str, list[Outcome]],
    metas: dict[str, dict[str, Any]],
    *,
    tasks: int,
    repeat: int,
    workers: int,
    ending: str,
    command: str,
    date: str | None = None,
) -> str:
    """What each part adds under each model, then the results of each model as `harness eval` writes them."""
    date = date or datetime.now().strftime("%Y-%m-%d")
    names = list(outcomes)
    runs = {(name, c.name): [o for o in outcomes[name] if o.config == c.name] for name in names for c in configs}
    whole = {key for key, found in runs.items() if complete(found, tasks, repeat)}
    full = next((c for c in configs if c.name == FULL), None)

    def cell(name: str, config: EvalConfig, show: Callable[[list[Outcome]], str]) -> str:
        return show(runs[name, config.name]) if (name, config.name) in whole else "–"

    def added(name: str, config: EvalConfig) -> str:
        if (name, FULL) not in whole:
            return "–"
        return cell(name, config, lambda found: difference(runs[name, FULL], found, repeat))

    def rate(found: list[Outcome]) -> str:
        return MEASURES["pass_rate"].show(average(found, "pass_rate") or 0.0)

    lines = [
        f"# Study · {', '.join(names)} · {date}",
        "",
        f"{len(configs)} configurations × {tasks} tasks × {repeat}, for each worker model.",
        "",
        f"- Command: `{command}`",
        f"- Machine: {platform.system()} {platform.machine()}, {os.cpu_count()} CPUs",
        *([f"- Not complete: {ending}. A dash stands for what did not run in full."] if ending else []),
        "",
    ]
    if full and len(configs) > 1:
        lines += [
            "## What each part adds",
            "",
            "Points of the pass rate that the full harness has more than the harness without the part. ± is the noise "
            "of the difference (one standard deviation, from the repeated runs); a smaller difference may be chance.",
            "",
            *table(
                ["Without", *names],
                *([label(c, full), *(added(name, c) for name in names)] for c in configs if c is not full),
            ),
            "",
        ]
    lines += [
        "## Passed, and dollars per passed task",
        "",
        *table(
            ["Harness", *names],
            *([c.name, *(f"{cell(n, c, rate)} · {cell(n, c, per_passed_task)}" for n in names)] for c in configs),
        ),
        "",
        *(
            "\n" + results_table(found, metas[name], date, workers).replace("### Results", f"## {name}", 1)
            for name, found in outcomes.items()
            if found
        ),
    ]
    return "\n".join(lines)


def label(config: EvalConfig, full: EvalConfig) -> str:
    """The parts that a configuration leaves out."""
    missing = [part for part in full.harness.parts if part not in config.harness.parts]
    return f"{', '.join(missing) or 'nothing'} (`{config.name}`)"


def write_study(text: str, names: list[str], results: Path) -> Path:
    results.mkdir(exist_ok=True)
    path = free_path(results, f"{datetime.now().strftime('%Y-%m-%d')}-study-{'+'.join(names)}")
    path.write_text(redact(text, secret_values()))
    return path
