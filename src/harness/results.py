"""What an eval found: every run's outcome, the measures per configuration with their noise, and the results files."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from statistics import fmean, variance
from typing import Any

from harness.trace import redact, secret_values


@dataclass
class Outcome:
    config: str
    task: str
    kind: str
    passed: bool
    detail: str
    steps: int
    """Replies of the worker."""
    seconds: float
    tokens: int | None = 0
    """Prompt and completion tokens of every model call in the run. None: the provider did not count them all."""
    passthroughs: int = 0
    """Times the reviewer let work through without approval, because its rounds were used up."""
    max_attempts: int = 1
    """How many attempts the configuration allows. Runs with more of them do not compare with those that had one."""
    calls: int = 0
    """Model calls: the worker's, the reviewer's, the screener's and those for handoff notes."""
    dollars: float | None = None
    """None: the cost of at least one call is not known."""
    finished: bool = False
    """The harness took the task as done, so none was left for a person. The hidden grader may still fail it."""


@dataclass(frozen=True)
class Measure:
    title: str
    of: Callable[[Outcome], float | None]
    show: Callable[[float], str]


MEASURES = {
    "pass_rate": Measure("Passed", lambda o: o.passed, "{:.0%}".format),
    "finished_rate": Measure("Without a person", lambda o: o.finished, "{:.0%}".format),
    "dollars": Measure("Cost", lambda o: o.dollars, "${:.4f}".format),
    "tokens": Measure("Tokens", lambda o: o.tokens, "{:,.0f}".format),
    "calls": Measure("Model calls", lambda o: o.calls, "{:.1f}".format),
    "steps": Measure("Steps", lambda o: o.steps, "{:.1f}".format),
    "minutes": Measure("Time", lambda o: o.seconds / 60, "{:.1f} min".format),
}
TOTALS = ("dollars", "tokens", "calls", "steps", "minutes")


def _values(outcomes: list[Outcome], measure: str) -> list[float] | None:
    values = [MEASURES[measure].of(o) for o in outcomes]
    known = [value for value in values if value is not None]
    return known if len(known) == len(values) else None


def _by_task(outcomes: list[Outcome]) -> list[list[Outcome]]:
    return [[o for o in outcomes if o.task == task] for task in dict.fromkeys(o.task for o in outcomes)]


def average(outcomes: list[Outcome], measure: str) -> float | None:
    """Every task counts the same, also when a stopped eval ran some of them more often."""
    per_task = [_values(runs, measure) for runs in _by_task(outcomes)]
    known = [fmean(values) for values in per_task if values]
    return fmean(known) if known and len(known) == len(per_task) else None


def total(outcomes: list[Outcome], measure: str) -> float | None:
    values = _values(outcomes, measure)
    return None if values is None else sum(values)


def noise(outcomes: list[Outcome], measure: str) -> float | None:
    """How far the average over one run of each task moves by chance: its standard deviation.

    It comes from how much the runs of the same task differ, not from how much the tasks differ. The average over N
    runs of each task moves √N times less. None if a task ran only once.
    """
    spreads = []
    for runs in _by_task(outcomes):
        values = _values(runs, measure)
        if values is None or len(values) < 2:
            return None
        spreads.append(variance(values))
    return sum(spreads) ** 0.5 / len(spreads) if spreads else None


def _shown(measure: str, value: float | None) -> str:
    return "unknown" if value is None else MEASURES[measure].show(value)


def _with_noise(outcomes: list[Outcome], measure: str) -> str:
    spread = noise(outcomes, measure)
    return _shown(measure, average(outcomes, measure)) + ("" if spread is None else f" ± {_shown(measure, spread)}")


def _rate(items: list[Outcome]) -> str:
    return f"{sum(o.passed for o in items)}/{len(items)}" if items else "–"


def _table(*rows: list[str]) -> list[str]:
    lines = [f"| {' | '.join(row)} |" for row in rows]
    return [lines[0], "|" + "---|" * len(rows[0]), *lines[1:]]


def _configuration(name: str, rows: list[Outcome]) -> list[str]:
    return [
        name,
        f"**{_rate(rows)}** ({_with_noise(rows, 'pass_rate')})",
        _rate([o for o in rows if o.kind == "code"]),
        _rate([o for o in rows if o.kind == "research"]),
        *(_with_noise(rows, measure) for measure in MEASURES if measure != "pass_rate"),
        str(sum(o.passthroughs for o in rows)),
        str(rows[0].max_attempts),
    ]


def _totals(name: str, task: str, rows: list[Outcome]) -> list[str]:
    finished = f"{sum(o.finished for o in rows)}/{len(rows)}"
    return [name, task, _rate(rows), finished, *(_shown(measure, total(rows, measure)) for measure in TOTALS)]


def _noise_lines(by_config: dict[str, list[Outcome]]) -> list[str]:
    known = {noise(rows, "steps") is not None for rows in by_config.values()}
    unknown = "The noise is unknown where no ± is shown: a task ran only once. `--repeat N` measures it."
    explained = (
        "± is the noise: how far the average over one run of each task moves by chance (one standard deviation, from "
        "the repeated runs)."
    )
    return [explained] * (True in known) + [unknown] * (False in known)


def results_table(outcomes: list[Outcome], meta: dict[str, Any], date: str | None = None, workers: int = 1) -> str:
    """`meta` says what produced the outcomes, as in their traces (see `run_meta`)."""
    date = date or datetime.now().strftime("%Y-%m-%d")
    tasks = list(dict.fromkeys(o.task for o in outcomes))
    configs = {name: [o for o in outcomes if o.config == name] for name in dict.fromkeys(o.config for o in outcomes)}
    runs = {(name, task): [o for o in rows if o.task == task] for name, rows in configs.items() for task in tasks}
    marks = {key: "".join("✓" if o.passed else "✗" for o in rows) for key, rows in runs.items()}
    titles = {measure: MEASURES[measure].title for measure in MEASURES}
    lines = [
        f"### Results · {meta['model']} via {meta['provider']} · {date}"
        + (f" · split {meta['split']}" if "split" in meta else "")
        + (f" · {workers} runs at once" if workers > 1 else ""),
        "",
        f"Harness version: {meta['harness']}",
        "",
        *_table(
            ["Role", "Provider", "Model", "Endpoint"],
            *([role, m["provider"], m["model"], m["base_url"]] for role, m in meta["roles"].items()),
        ),
        "",
        "Averages per run; every task counts the same:",
        "",
        *_table(
            [
                "Harness",
                "Passed",
                "Code",
                "Research",
                *list(titles.values())[1:],
                "Pass-throughs (total)",
                "Max attempts",
            ],
            *(_configuration(name, rows) for name, rows in configs.items()),
        ),
        "",
        *_noise_lines(configs),
        "",
        "<details><summary>Per task</summary>",
        "",
        *_table(["Task", *configs], *([task, *(marks[name, task] for name in configs)] for task in tasks)),
        "",
        "Totals of all runs:",
        "",
        *_table(
            ["Harness", "Task", "Passed", "Without a person", *(titles[measure] for measure in TOTALS)],
            *(
                row
                for name, rows in configs.items()
                for row in [
                    *(_totals(name, task, runs[name, task]) for task in tasks if runs[name, task]),
                    _totals(name, "**all**", rows),
                ]
            ),
        ),
        "",
        "</details>",
        "",
    ]
    return "\n".join(lines)


def results_path(outcomes: list[Outcome], model_name: str, results_dir: Path) -> Path:
    """Date, model and the configurations compared, never an existing file: two evals never overwrite each other."""
    model = model_name.replace("/", "-").replace(":", "-")
    configs = "+".join(dict.fromkeys(o.config for o in outcomes))
    stem = f"{datetime.now().strftime('%Y-%m-%d')}-{model}-{configs}"
    path, n = results_dir / f"{stem}.md", 2
    while path.exists():
        path, n = results_dir / f"{stem}-{n}.md", n + 1
    return path


def write_results(outcomes: list[Outcome], meta: dict[str, Any], results_dir: Path, workers: int = 1) -> Path:
    results_dir.mkdir(exist_ok=True)
    path = results_path(outcomes, meta["model"], results_dir)
    path.write_text(redact(results_table(outcomes, meta, workers=workers), secret_values()))
    return path
