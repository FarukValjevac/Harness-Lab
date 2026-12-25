"""Evals: run the task suite under several harness configurations and compare pass rates.

This is how the repository backs up its claim that the harness matters more than the model:
the same model, the same tasks, one harness part switched off at a time.
"""

import json
import threading
import time
import tomllib
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, get_args

from langchain_core.language_models import BaseChatModel
from pydantic import BaseModel, ValidationError

from harness.agent import CRASH, RunResult, run_session
from harness.config import Config, HarnessConfig, Part, toml_list, v1_settings
from harness.cost import call_record
from harness.dispatch import dispatch
from harness.grading import Grade, Suite, fresh_copy, grade_code, grade_research
from harness.job import Job, research_heading, run_job
from harness.judge import SCORES, judge
from harness.langfuse import connect
from harness.parts.tools import SandboxError, problems
from harness.results import UNGRADED, Outcome
from harness.task import TaskSpec
from harness.tools.shell import Runner, StoppableRunner, make_runner
from harness.trace import Tracer, read_trace, redact, secret_values, summarize_trace

GRADER_OUTPUT = "grader.txt"
"""What the hidden tests printed in a failed run, in its folder. For whoever studies failures."""


class EvalStopped(Exception):
    """Something that no configuration causes, such as a rate limit: a run would count as failed for no reason."""


@dataclass(frozen=True)
class EvalConfig:
    name: str
    harness: HarnessConfig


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
    judge_model: BaseChatModel | None = None,
) -> Outcome:
    started, finished = time.monotonic(), False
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
        finished = all(step.id in summary.passed for step in task.steps)
        failure = next((why for why in summary.left_for_person.values() if why.startswith(CRASH)), "")
        if failure:  # a crash is a failed run, not a skipped one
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
        finished = False
        grade = Grade(False, f"crash: {type(exc).__name__}: {exc}")
    if grade.output and not grade.passed:  # next to the workspace, where the agent never sees it
        (run_dir / GRADER_OUTPUT).write_text(redact(grade.output, secret_values()))
    records = read_trace(tracer.path) if tracer.path.exists() else []
    spent = summarize_trace(records)
    outcome = Outcome(
        eval_config.name,
        task.id,
        task.kind,
        grade.passed,
        grade.detail,
        steps=sum(r["event"] == "model" for r in records),
        seconds=round(time.monotonic() - started, 1),
        tokens=None if spent.uncounted else spent.tokens,
        passthroughs=sum(r["event"] == "review_passthrough" for r in records),
        max_attempts=eval_config.harness.max_attempts,
        calls=spent.model_calls,
        dollars=None if spent.unknown_costs else spent.cost,
        finished=finished,
    )
    if judge_model and task.kind == "research" and (reference := suite.research_grader(task.id).reference):
        answer_file = run_dir / "workspace/research" / f"{task.id}.md"
        answer = answer_file.read_text() if answer_file.is_file() else ""
        answer = answer.removeprefix(research_heading(task)).strip()
        return judged(outcome, judge_model, task, reference, answer, config, tracer)
    return outcome


def judged(
    outcome: Outcome,
    model: BaseChatModel,
    task: TaskSpec,
    reference: str,
    answer: str,
    config: Config,
    tracer: Tracer,
) -> Outcome:
    """The outcome with the judge's grade, and what that cost."""
    if not answer:
        return replace(outcome, grade="F", judge_score=SCORES["F"])
    result = judge(model, task.goal, reference, answer)
    call = call_record(model, result.reply, config.prices) if result.reply else None
    verdict = result.verdict
    data = verdict.model_dump(exclude={"reason"}) if verdict else {"grade": ""}
    tracer.emit("judge", {**data, "detail": verdict.reason if verdict else result.problem, "call": call})
    return replace(
        outcome,
        grade=verdict.grade if verdict else UNGRADED,
        judge_score=verdict.score if verdict else None,
        judge_dollars=call["cost"] if call else 0.0,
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
    judge_model: BaseChatModel | None = None,
    progress: Callable[[Outcome], None] = lambda _: None,
    workers: int = 1,
    outcomes: list[Outcome] | None = None,
    *,
    starting: Callable[[EvalConfig], EvalConfig] = lambda config: config,
    meta: dict[str, Any],
) -> list[Outcome]:
    """Every task under every configuration, `workers` runs at once.

    The outcomes are in the order of the runs, whichever finishes first. `outcomes` receives them while the eval goes
    on, so a caller still has them when it is stopped. `progress` hears of one run at a time, as they finish, in the
    thread that made it; before the run, `starting` gives its configuration there. `meta` (see `run_meta`) starts every
    trace.

    With several workers, Ctrl-C raises once every command has ended and nothing is recorded any more. Threads may still
    wait for a model then, and go on with their run after it answers: end the process. A second Ctrl-C would disturb
    this; `stopped_once` ignores it.
    """
    runner = runner or make_runner(config.sandbox)
    outcomes = [] if outcomes is None else outcomes
    runs = [(c, task, n) for c in configs for task in suite.tasks(tasks) for n in range(1, repeat + 1)]
    finished: dict[int, Outcome] = {}
    langfuse = connect()
    saving, stopped = threading.Lock(), False

    def work(index: int) -> None:
        eval_config, task, n = runs[index]
        with saving:
            eval_config = starting(eval_config)
        run_dir = out / eval_config.name / (task.id if repeat == 1 else f"{task.id}-{n}")
        # LangChain changes a model on its first call, which fails while another thread uses the same one
        own = model.model_copy()
        others = [role and role.model_copy() for role in (reviewer, screener, judge_model)]
        outcome = run_one(suite, task, eval_config, config, own, run_dir, runner, meta, session, *others)
        with saving:
            if stopped:  # what the stop did to the end of a run is not its result
                return
            finished[index] = outcome
            outcomes[:] = [finished[i] for i in sorted(finished)]
            # saved after every run, so stopping the eval keeps everything finished so far
            (out / "results.json").write_text(json.dumps([asdict(o) for o in outcomes], indent=1))
            progress(outcome)
        if langfuse:  # after it is saved, so a stop while sending loses no result
            tags = [out.name, eval_config.name]
            langfuse.send(run_dir / "trace.jsonl", tags, session="/".join([*tags, run_dir.name]))

    def interrupt() -> None:
        nonlocal stopped
        with saving:
            stopped = True
        runner.interrupt()

    dispatch(range(len(runs)), work, workers, interrupt)
    return outcomes


def eval_dir(base: Path, model_name: str) -> Path:
    safe = "".join(c if c.isalnum() else "-" for c in model_name).strip("-")
    return base / f"eval-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{safe}"
