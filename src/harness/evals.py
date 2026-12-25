"""Evals: run the task suite under several harness configurations and compare pass rates.

This is how the repository backs up its claim that the harness matters more than the model:
the same model, the same tasks, one harness part switched off at a time.
"""

import json
import threading
import time
import tomllib
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, get_args

from langchain_core.language_models import BaseChatModel
from pydantic import BaseModel, ValidationError

from harness.agent import CRASH, RunResult, run_session
from harness.config import Config, HarnessConfig, Part, toml_list, v1_settings
from harness.dispatch import dispatch
from harness.grading import Grade, Suite, fresh_copy, grade_code, grade_research
from harness.job import Job, run_job
from harness.parts.tools import SandboxError, problems
from harness.task import TaskSpec
from harness.tools.shell import Runner, StoppableRunner, make_runner
from harness.trace import Tracer, read_trace, redact, secret_values


class EvalStopped(Exception):
    """Something that no configuration causes, such as a rate limit: a run would count as failed for no reason."""


@dataclass(frozen=True)
class EvalConfig:
    name: str
    harness: HarnessConfig


@dataclass
class Outcome:
    config: str
    task: str
    kind: str
    passed: bool
    detail: str
    steps: int
    seconds: float
    tokens: int = 0
    """Prompt and completion tokens of every model call in the run."""
    passthroughs: int = 0
    """Times the reviewer let work through without approval, because its rounds were used up."""
    max_attempts: int = 1
    """How many attempts the configuration allows. Runs with more of them do not compare with those that had one."""


class Dropped(BaseModel):
    """The setting that only an eval's entry has."""

    drop: list[Part] = []


def load_configs(path: Path, base: HarnessConfig, only: list[str] | None = None) -> list[EvalConfig]:
    """The configurations to compare: `base` without the parts in `drop`, and with any other setting replaced."""
    entries = tomllib.loads(path.read_text())["config"]
    configs = []
    for entry in entries:
        name = entry.pop("name")
        if only and name not in only:
            continue
        try:
            configs.append(EvalConfig(name, _without_dropped(name, entry, base)))
        except ValidationError as exc:
            raise ValueError(f'"{name}": {"; ".join(problems(exc))}') from exc
    names = [config.name for config in configs]
    if twice := next((name for name in names if names.count(name) > 1), None):
        raise ValueError(f'two configurations are named "{twice}", and their runs would share a folder')
    return configs


def _without_dropped(name: str, entry: dict[str, Any], base: HarnessConfig) -> HarnessConfig:
    drop = Dropped.model_validate(entry).drop
    old, off, line = v1_settings(entry)
    if old:
        parts = [part for part in get_args(Part) if part in drop or part in off]
        what = f'"{name}": replace {", ".join(old)} with the following (every other part in harness.toml stays on)'
        raise ValueError("\n".join([what, toml_list("drop", parts), *line]))
    settings = {**base.model_dump(), **{key: value for key, value in entry.items() if key != "drop"}}
    parts = HarnessConfig.model_validate(settings).parts
    if "Budget" not in parts and "Budget" not in drop:  # an eval runs unattended
        raise ValueError(
            f'nothing limits the steps and time of "{name}": '
            'add "Budget" to `parts`, or to `drop` if that is what you want to measure'
        )
    return HarnessConfig.model_validate({**settings, "parts": [part for part in parts if part not in drop]})


def run_one(
    suite: Suite,
    task: TaskSpec,
    eval_config: EvalConfig,
    config: Config,
    model: BaseChatModel,
    run_dir: Path,
    runner: Runner,
    meta: dict[str, Any],
    session: Callable[..., RunResult] = run_session,
    reviewer: BaseChatModel | None = None,
    screener: BaseChatModel | None = None,
) -> Outcome:
    started = time.monotonic()
    tracer = Tracer(run_dir, meta=meta)
    try:
        ws = fresh_copy(suite, run_dir / "workspace", task)
        job = Job(ws)
        job.start([task])
        summary = run_job(
            job,
            config.model_copy(update={"harness": eval_config.harness}),
            model,
            reviewer=reviewer,
            screener=screener,
            session=session,
            runner=runner,
            emit=tracer.emit,
            resumable=False,  # a stopped eval starts its runs anew
        )
        if summary.paused:
            raise EvalStopped(summary.paused)
        failure = summary.left_for_person.get(task.id, "")
        if failure.startswith(CRASH):  # a crash is a failed run, not a skipped one
            grade = Grade(False, failure)
        elif task.kind == "code":
            grade = grade_code(suite, task, ws, runner)
        else:
            answer_file = ws / "research" / f"{task.id}.md"
            grade = (
                grade_research(suite, task, answer_file.read_text())
                if answer_file.exists()
                else Grade(False, "no answer")
            )
    except EvalStopped:
        raise
    except SandboxError as exc:
        raise EvalStopped(str(exc)) from exc
    except Exception as exc:  # and so is one of the harness itself
        grade = Grade(False, f"crash: {type(exc).__name__}: {exc}")
    records = read_trace(tracer.path) if tracer.path.exists() else []
    calls = [r for r in records if r["event"] == "model"]
    tokens = sum(r.get("prompt_tokens", 0) + r.get("completion_tokens", 0) for r in calls)
    passthroughs = sum(r["event"] == "review_passthrough" for r in records)
    seconds = round(time.monotonic() - started, 1)
    return Outcome(
        eval_config.name,
        task.id,
        task.kind,
        grade.passed,
        grade.detail,
        len(calls),
        seconds,
        tokens,
        passthroughs,
        eval_config.harness.max_attempts,
    )


def run_eval(
    suite: Suite,
    configs: list[EvalConfig],
    config: Config,
    model: BaseChatModel,
    out: Path,
    tasks: list[str] | None = None,
    repeat: int = 1,
    runner: StoppableRunner | None = None,
    session: Callable[..., RunResult] = run_session,
    reviewer: BaseChatModel | None = None,
    screener: BaseChatModel | None = None,
    progress: Callable[[Outcome], None] = lambda _: None,
    workers: int = 1,
    outcomes: list[Outcome] | None = None,
    *,
    meta: dict[str, Any],
) -> list[Outcome]:
    """Every task under every configuration, `workers` runs at once.

    The outcomes are in the order of the runs, whichever finishes first. `outcomes` receives them while the eval goes
    on, so a caller still has them when it is stopped. `progress` hears of one run at a time, as they finish. `meta`
    (see `run_meta`) starts every trace.

    With several workers, Ctrl-C raises once every command has ended and nothing is recorded any more. Threads may still
    wait for a model then, and go on with their run after it answers: end the process. A second Ctrl-C would disturb
    this; `stopped_once` ignores it.
    """
    runner = runner or make_runner(config.sandbox)
    outcomes = [] if outcomes is None else outcomes
    runs = [(c, task, n) for c in configs for task in suite.tasks(tasks) for n in range(1, repeat + 1)]
    finished: dict[int, Outcome] = {}
    saving, stopped = threading.Lock(), False

    def work(index: int) -> None:
        eval_config, task, n = runs[index]
        run_dir = out / eval_config.name / (task.id if repeat == 1 else f"{task.id}-{n}")
        # LangChain changes a model on its first call, which fails while another thread uses the same one
        own = model.model_copy()
        own_reviewer, own_screener = (role and role.model_copy() for role in (reviewer, screener))
        outcome = run_one(
            suite, task, eval_config, config, own, run_dir, runner, meta, session, own_reviewer, own_screener
        )
        with saving:
            if stopped:  # what the stop did to the end of a run is not its result
                return
            finished[index] = outcome
            outcomes[:] = [finished[i] for i in sorted(finished)]
            # saved after every run, so stopping the eval keeps everything finished so far
            (out / "results.json").write_text(json.dumps([asdict(o) for o in outcomes], indent=1))
            progress(outcome)

    def interrupt() -> None:
        nonlocal stopped
        with saving:
            stopped = True
        runner.interrupt()

    dispatch(range(len(runs)), work, workers, interrupt)
    return outcomes


def _rate(items: list[Outcome]) -> str:
    return f"{sum(o.passed for o in items)}/{len(items)}" if items else "–"


def results_table(outcomes: list[Outcome], meta: dict[str, Any], date: str | None = None, workers: int = 1) -> str:
    """`meta` says what produced the outcomes, as in their traces (see `run_meta`)."""
    date = date or datetime.now().strftime("%Y-%m-%d")
    configs = list(dict.fromkeys(o.config for o in outcomes))
    tasks = list(dict.fromkeys(o.task for o in outcomes))
    lines = [
        f"### Results · {meta['model']} via {meta['provider']} · {date}"
        + (f" · split {meta['split']}" if "split" in meta else "")
        + (f" · {workers} runs at once" if workers > 1 else ""),
        "",
        f"Harness version: {meta['harness']}",
        "",
        "| Role | Provider | Model | Endpoint |",
        "|---|---|---|---|",
        *(f"| {role} | {m['provider']} | {m['model']} | {m['base_url']} |" for role, m in meta["roles"].items()),
        "",
        "| Harness | Passed | Code | Research | Avg steps | Avg time | Avg tokens | Pass-throughs | Max attempts |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for name in configs:
        rows = [o for o in outcomes if o.config == name]
        passed = sum(o.passed for o in rows)
        minutes = sum(o.seconds for o in rows) / len(rows) / 60
        lines.append(
            f"| {name} | **{passed}/{len(rows)}** ({passed / len(rows):.0%}) "
            f"| {_rate([o for o in rows if o.kind == 'code'])} | {_rate([o for o in rows if o.kind == 'research'])} "
            f"| {sum(o.steps for o in rows) / len(rows):.1f} | {minutes:.1f} min "
            f"| {sum(o.tokens for o in rows) / len(rows):,.0f} | {sum(o.passthroughs for o in rows)} "
            f"| {rows[0].max_attempts} |"
        )
    lines += [
        "",
        "<details><summary>Per task</summary>",
        "",
        "| Task | " + " | ".join(configs) + " |",
        "|---|" + "---|" * len(configs),
    ]
    for task in tasks:
        cells = []
        for name in configs:
            runs = [o for o in outcomes if o.config == name and o.task == task]
            cells.append("✓" * sum(o.passed for o in runs) + "✗" * sum(not o.passed for o in runs))
        lines.append(f"| {task} | " + " | ".join(cells) + " |")
    lines += ["", "</details>", ""]
    return "\n".join(lines)


def eval_dir(base: Path, model_name: str) -> Path:
    safe = "".join(c if c.isalnum() else "-" for c in model_name).strip("-")
    return base / f"eval-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{safe}"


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


def as_records(outcomes: list[Outcome]) -> list[dict[str, Any]]:
    return [asdict(o) for o in outcomes]
