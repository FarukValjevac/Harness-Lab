"""What an eval found: every run's outcome, the measures per configuration with their noise, and the results files."""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from statistics import fmean, variance
from typing import Any

from harness.trace import redact, secret_values

UNGRADED = "?"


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
    grade: str = ""
    """The judge's, for a research answer: A, B, C, F or `UNGRADED`. Empty: the task has no reference answer."""
    judge_score: float | None = None
    """The grade as a number from 0 to 3. None: there is no grade."""
    judge_dollars: float | None = 0.0
    """What the judge cost, which is not in `dollars`. None: not known."""


@dataclass(frozen=True)
class Measure:
    title: str
    of: Callable[[Outcome], float | None]
    show: Callable[[float], str]
    skip_unknown: bool = False
    """Leave out the runs without a value, instead of calling the average unknown."""


MEASURES = {
    "pass_rate": Measure("Passed", lambda o: o.passed, "{:.0%}".format),
    "finished_rate": Measure("Without a person", lambda o: o.finished, "{:.0%}".format),
    "dollars": Measure("Cost", lambda o: o.dollars, "${:.4f}".format),
    "tokens": Measure("Tokens", lambda o: o.tokens, "{:,.0f}".format),
    "calls": Measure("Model calls", lambda o: o.calls, "{:.1f}".format),
    "steps": Measure("Steps", lambda o: o.steps, "{:.1f}".format),
    "minutes": Measure("Time", lambda o: o.seconds / 60, "{:.1f} min".format),
    "judge_score": Measure("Judge (0 to 3)", lambda o: o.judge_score, "{:.2f}".format, skip_unknown=True),
    "judge_dollars": Measure("Judge cost", lambda o: o.judge_dollars, "${:.4f}".format),
}
RULED = {
    "pass_rate": "pass_rate",
    "judge_score": "judge_score",
    "dollars_per_task": "dollars",
    "minutes_per_task": "minutes",
}
"""The measures that `improve.toml` sets limits for, under its names, and what they are called here."""
JUDGED = ("judge_score", "judge_dollars")
"""Shown only when the judge graded something."""
TOTALS = ("dollars", "tokens", "calls", "steps", "minutes")


def _values(outcomes: list[Outcome], measure: str) -> list[float] | None:
    values = [MEASURES[measure].of(o) for o in outcomes]
    known = [value for value in values if value is not None]
    return known if len(known) == len(values) else None


def _by_task(outcomes: list[Outcome], measure: str) -> list[list[Outcome]]:
    if MEASURES[measure].skip_unknown:
        outcomes = [o for o in outcomes if MEASURES[measure].of(o) is not None]
    return [[o for o in outcomes if o.task == task] for task in dict.fromkeys(o.task for o in outcomes)]


def average(outcomes: list[Outcome], measure: str) -> float | None:
    """Every task counts the same, also when a stopped eval ran some of them more often."""
    per_task = [_values(runs, measure) for runs in _by_task(outcomes, measure)]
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
    for runs in _by_task(outcomes, measure):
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


def table(*rows: list[str]) -> list[str]:
    lines = [f"| {' | '.join(row)} |" for row in rows]
    return [lines[0], "|" + "---|" * len(rows[0]), *lines[1:]]


def _configuration(name: str, rows: list[Outcome], measures: list[str]) -> list[str]:
    return [
        name,
        f"**{_rate(rows)}** ({_with_noise(rows, 'pass_rate')})",
        _rate([o for o in rows if o.kind == "code"]),
        _rate([o for o in rows if o.kind == "research"]),
        *(_with_noise(rows, measure) for measure in measures),
        str(sum(o.passthroughs for o in rows)),
        str(rows[0].max_attempts),
    ]


def _marks(rows: list[Outcome]) -> str:
    """How each run went, and the grade of each that has one: `✓✗ AF`."""
    marks = "".join("✓" if o.passed else "✗" for o in rows)
    return " ".join([marks, *filter(None, ["".join(o.grade for o in rows)])])


def _totals(name: str, task: str, rows: list[Outcome], measures: list[str]) -> list[str]:
    finished = f"{sum(o.finished for o in rows)}/{len(rows)}"
    return [name, task, _rate(rows), finished, *(_shown(measure, total(rows, measure)) for measure in measures)]


def _noise_lines(by_config: dict[str, list[Outcome]]) -> list[str]:
    known = {noise(rows, "steps") is not None for rows in by_config.values()}
    unknown = "The noise is unknown where no ± is shown: a task ran only once. `--repeat N` measures it."
    explained = (
        "± is the noise: how far the average over one run of each task moves by chance (one standard deviation, from "
        "the repeated runs)."
    )
    return [explained] * (True in known) + [unknown] * (False in known)


def _judge_lines(outcomes: list[Outcome]) -> list[str]:
    if not any(o.grade for o in outcomes):
        return []
    ungraded = Counter(o.config for o in outcomes if o.grade == UNGRADED)
    left_out = (
        f" Answers that it could not grade (`{UNGRADED}`) are left out, so the averages may cover different tasks: "
        f"{', '.join(f'{name} {count}' for name, count in ungraded.items())}. The noise of the grade is unknown when a "
        "task has fewer than two grades."
    )
    return [
        "The judge graded the answers to tasks with a reference answer: A = 3, B = 2, C = 1, F = 0."
        + (left_out if ungraded else "")
    ]


def results_table(outcomes: list[Outcome], meta: dict[str, Any], date: str | None = None, workers: int = 1) -> str:
    """`meta` says what produced the outcomes, as in their traces (see `run_meta`)."""
    date = date or datetime.now().strftime("%Y-%m-%d")
    tasks = list(dict.fromkeys(o.task for o in outcomes))
    configs = {name: [o for o in outcomes if o.config == name] for name in dict.fromkeys(o.config for o in outcomes)}
    runs = {(name, task): [o for o in rows if o.task == task] for name, rows in configs.items() for task in tasks}
    marks = {key: _marks(rows) for key, rows in runs.items()}
    titles = {measure: MEASURES[measure].title for measure in MEASURES}
    judged = _judge_lines(outcomes)
    averages = [measure for measure in MEASURES if measure != "pass_rate" and (judged or measure not in JUDGED)]
    totals = [*TOTALS, *(["judge_dollars"] if judged else [])]
    lines = [
        f"### Results · {meta['model']} via {meta['provider']} · {date}"
        + (f" · split {meta['split']}" if "split" in meta else "")
        + (f" · {workers} runs at once" if workers > 1 else ""),
        "",
        f"Harness version: {meta['harness']}",
        "",
        *table(
            ["Role", "Provider", "Model", "Endpoint"],
            *([role, m["provider"], m["model"], m["base_url"]] for role, m in meta["roles"].items()),
        ),
        "",
        "Averages per run; every task counts the same:",
        "",
        *table(
            [
                "Harness",
                "Passed",
                "Code",
                "Research",
                *(titles[measure] for measure in averages),
                "Pass-throughs (total)",
                "Max attempts",
            ],
            *(_configuration(name, rows, averages) for name, rows in configs.items()),
        ),
        "",
        *_noise_lines(configs),
        *judged,
        "",
        "<details><summary>Per task</summary>",
        "",
        *table(["Task", *configs], *([task, *(marks[name, task] for name in configs)] for task in tasks)),
        "",
        "Totals of all runs:",
        "",
        *table(
            ["Harness", "Task", "Passed", "Without a person", *(titles[measure] for measure in totals)],
            *(
                row
                for name, rows in configs.items()
                for row in [
                    *(_totals(name, task, runs[name, task], totals) for task in tasks if runs[name, task]),
                    _totals(name, "**all**", rows, totals),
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
    return free_path(results_dir, f"{datetime.now().strftime('%Y-%m-%d')}-{model}-{configs}")


def free_path(folder: Path, stem: str) -> Path:
    path, n = folder / f"{stem}.md", 2
    while path.exists():
        path, n = folder / f"{stem}-{n}.md", n + 1
    return path


def write_results(outcomes: list[Outcome], meta: dict[str, Any], results_dir: Path, workers: int = 1) -> Path:
    results_dir.mkdir(exist_ok=True)
    path = results_path(outcomes, meta["model"], results_dir)
    path.write_text(redact(results_table(outcomes, meta, workers=workers), secret_values()))
    return path
