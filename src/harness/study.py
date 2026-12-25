"""A study: the same configurations of the harness under several worker models, to see what each part adds to which."""

import os
import platform
import tomllib
from collections.abc import Callable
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


class StudyModel(ModelConfig):
    """A worker model of `study.toml`: the settings of `[models.worker]`, and how much it can read at once."""

    context_tokens: int | None = None


def load_models(path: Path, names: list[str], config: Config) -> dict[str, Config]:
    """For each name, the settings of harness.toml with that worker model."""
    tables = tomllib.loads(path.read_text()).get("models", {})
    if unknown := [name for name in names if name not in tables]:
        raise ValueError(f"no [models.{unknown[0]}]; it has {', '.join(tables) or 'no models'}")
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


def unpriced(config: Config) -> list[str]:
    """The models that work or judge in a study whose cost nobody would know."""
    roles: tuple[Role, ...] = ("worker", "reviewer", "screener", "judge")
    used = [config.model(role) for role in roles]
    return sorted({m.model for m in used if m.provider not in REPORTS_COST and m.model not in config.prices})


class Limit:
    """What the runs of all models together may cost, the judge included."""

    def __init__(self, dollars: float | None, runs: int, workers: int = 1) -> None:
        self.dollars = dollars
        self.runs = runs
        """How many have not ended yet."""
        self.workers = workers
        self.spent = 0.0
        self.highest = 0.0

    def add(self, outcome: Outcome) -> None:
        """Count a run, and stop the study if those that are at work or start next may not fit."""
        self.runs -= 1
        if self.dollars is None:
            return
        if outcome.dollars is None or outcome.judge_dollars is None:
            raise EvalStopped("the cost of a model call is not known, so the limit cannot be kept")
        cost = outcome.dollars + outcome.judge_dollars
        self.spent += cost
        self.highest = max(self.highest, cost)
        if self.spent + self.highest * min(self.workers, self.runs) > self.dollars:
            raise EvalStopped(f"the limit of ${self.dollars:g} has no room for more runs (${self.spent:.2f} spent)")

    def for_run(self, configs: list[EvalConfig]) -> list[EvalConfig]:
        """The configurations with no run allowed to spend more than what is left now."""
        if self.dollars is None:
            return configs
        left = self.dollars - self.spent
        return [
            EvalConfig(c.name, c.harness.model_copy(update={"max_dollars": min(c.harness.max_dollars or left, left)}))
            if "Budget" in c.harness.parts
            else c
            for c in configs
        ]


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
