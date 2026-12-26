"""Command-line entry point: `harness <command>`."""

import argparse
import contextlib
import getpass
import os
import signal
import stat
import sys
import tempfile
import traceback
from collections.abc import Callable, Collection, Iterable, Sequence
from math import isfinite
from pathlib import Path
from typing import Any, get_args

from langchain_core.exceptions import ModelError
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import tool
from pydantic import ValidationError

from harness import __version__
from harness.calibrate import Calibration, Place, calibrations, settle, unusable
from harness.config import CONFIG_FILE, Config, Part, Role, load_config, parse_config
from harness.cost import Spending
from harness.evals import EvalStopped, eval_dir, load_configs, run_eval
from harness.fence import load_settings
from harness.gen import KINDS, GeneratedKind, NoCandidateError, NoProjectError, generate
from harness.grading import Split, Suite, load_suite
from harness.history import as_table, chart, entries
from harness.improve import Decision, Status, Steps, go_on, is_code, status, stop
from harness.improve_code import branch_name
from harness.job import Job, run_job
from harness.langfuse import Langfuse, connect
from harness.lessons import accept_lessons, analyse, failures_markdown, proposals
from harness.models import MissingKeyError, role_model, session_models
from harness.parts.tool_repair import argument_error, repaired
from harness.parts.tools import SandboxError, ToolError, problems
from harness.purse import Cost
from harness.repo import STATE_DIR, JobError, NotDiscardedError, user_identity
from harness.results import Outcome, total, write_results
from harness.rounds import Bench, Lab, RoundError, only_one
from harness.study import Limit, load_models, study_text, unpriced, write_study
from harness.task import SpecError, load_task
from harness.tools.shell import STOP_SIGNALS, make_runner, stopped_once
from harness.trace import Tracer, fan_out, new_run_dir, read_trace, redact, run_meta, summarize_trace, write_html
from harness.versions import FIRST, diff, load_version, version_in_use, version_names


def at_least_one(value: str) -> int:
    if (number := int(value)) < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def positive(value: str) -> float:
    if not isfinite(number := float(value)) or number <= 0:
        raise argparse.ArgumentTypeError("must be above 0")
    return number


def at_least_two(value: str) -> int:
    if (number := int(value)) < 2:
        raise argparse.ArgumentTypeError("must be at least 2: one run can be luck")
    return number


def some_text(value: str) -> str:
    if not value.strip():
        raise argparse.ArgumentTypeError("must not be empty: name the proposal and, to reject it, say why")
    return value.strip()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="harness",
        description="Run a coding or research agent inside a harness of guides, checks and memory.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="<command>")
    commands.add_parser("ping", help="check that each configured role's model answers and can call tools")
    run = commands.add_parser("run", help="run the agent on a workspace until its features pass")
    run.add_argument("workspace", type=Path, help="the directory the agent works in")
    run.add_argument("--task", type=Path, action="append", default=[], help="task spec (.toml); repeat for more")
    existing = run.add_mutually_exclusive_group()
    existing.add_argument("--resume", action="store_true", help="continue the job already in the workspace")
    existing.add_argument("--start-over", action="store_true", help="replace an unfinished job in the workspace")
    run.add_argument(
        "--runs",
        type=Path,
        default=Path("runs"),
        help="where traces are written, outside the workspace (default: runs/)",
    )
    ev = commands.add_parser("eval", help="run the task suite under several harness configurations")
    ev.add_argument("--suite", type=Path, help="task suite (default: practice/easy/, with --split practice/hard/)")
    ev.add_argument("--configs", type=Path, default=Path("evals.toml"), help="configurations to compare")
    ev.add_argument("--only", default="", help="comma-separated config names, e.g. bare,full")
    chosen = ev.add_mutually_exclusive_group()
    chosen.add_argument("--tasks", default="", help="comma-separated task ids (default: all)")
    chosen.add_argument("--split", choices=get_args(Split), help="run only the tasks of this split")
    ev.add_argument("--repeat", type=int, default=1, help="runs per task and config")
    ev.add_argument("--workers", type=at_least_one, default=1, help="runs at the same time (default: 1)")
    ev.add_argument("--runs", type=Path, default=Path("runs"))
    ev.add_argument("--results", type=Path, default=Path("results"))
    study = commands.add_parser("study", help="compare what each part adds under several worker models")
    study.add_argument("--models", required=True, help="comma-separated names of models in the models file")
    study.add_argument("--models-file", type=Path, default=Path("study.toml"), help="default: study.toml")
    study.add_argument("--configs", type=Path, default=Path("evals.toml"), help="configurations to compare")
    study.add_argument("--only", default="", help="comma-separated config names, e.g. full,no-guides")
    study.add_argument("--split", choices=get_args(Split), default="held-out", help="default: held-out")
    study.add_argument("--repeat", type=at_least_one, default=1, help="runs per task, config and model")
    study.add_argument("--limit-usd", type=positive, help="stop before all runs together cost more")
    study.add_argument("--workers", type=at_least_one, default=1, help="runs at the same time (default: 1)")
    study.add_argument("--suite", type=Path, default=Path("practice/hard"))
    study.add_argument("--runs", type=Path, default=Path("runs"))
    study.add_argument("--results", type=Path, default=Path("results"))
    gen = commands.add_parser("gen-tasks", help="let a model write a candidate for a hard task")
    gen.add_argument("--kind", choices=KINDS, required=True, help="the kind of task, each testing one harness part")
    gen.add_argument("--seed", type=int, required=True, help="picks which rules of the project the task is about")
    gen.add_argument(
        "--generator", choices=get_args(Role), default="worker", help="whose model writes it (default: worker)"
    )
    gen.add_argument("--project", type=Path, default=Path("practice/hard/workspace"), help="the practice project")
    gen.add_argument("--out", type=Path, default=Path("runs/candidates"), help="where the candidate is written")
    cal = commands.add_parser("calibrate", help="admit the candidates that a model without the harness mostly fails")
    cal.add_argument("--candidates", type=Path, default=Path("runs/candidates"), help="where gen-tasks wrote them")
    cal.add_argument("--tasks", default="", help="comma-separated task ids (default: all candidates)")
    cal.add_argument("--split", choices=get_args(Place), default="eval", help="where admitted tasks go (default: eval)")
    cal.add_argument("--repeat", type=at_least_two, default=3, help="runs per task (default: 3)")
    cal.add_argument("--workers", type=at_least_one, default=1, help="runs at the same time (default: 1)")
    cal.add_argument("--hard", type=Path, default=Path("practice/hard"), help="the suite they join")
    cal.add_argument("--data", type=Path, default=Path("DATA.md"), help="the file that records the outcome")
    cal.add_argument("--configs", type=Path, default=Path("evals.toml"), help='the file with the configuration "bare"')
    cal.add_argument("--runs", type=Path, default=Path("runs"))
    lessons = commands.add_parser("lessons", help="summarise failures in traces and propose rules for AGENTS.md")
    lessons.add_argument("runs", type=Path, nargs="?", default=Path("runs"), help="directory with traces")
    lessons.add_argument("--workspace", type=Path, help="workspace whose AGENTS.md may receive accepted rules")
    lessons.add_argument("--min-runs", type=int, default=2, help="propose a rule after this many failing runs")
    versions = commands.add_parser("versions", help="list the harness's versions, or show what changed between two")
    versions.add_argument("names", nargs="*", metavar="VERSION", help="two versions to compare, e.g. v001 v002")
    imp = commands.add_parser("improve", help="let a model propose a better version, and measure it once you approve")
    answer = imp.add_mutually_exclusive_group()
    answer.add_argument("--approve", metavar="ID", type=some_text, help="approve the proposal with this id, and go on")
    answer.add_argument(
        "--reject", nargs=2, metavar=("ID", "REASON"), type=some_text, help="send it back with your reason"
    )
    answer.add_argument("--stop", action="store_true", help="end the round; without a verdict nothing changes")
    answer.add_argument("--status", action="store_true", help="show where the round stands")
    answer.add_argument(
        "--history",
        action="store_true",
        help="list what every round tried, or why it tried nothing, and draw the scores in results/rounds.svg",
    )
    imp.add_argument(
        "--study",
        choices=("eval", "tiny"),
        default="eval",
        help="the split it may study in a new round (default: eval)",
    )
    imp.add_argument(
        "--level",
        choices=("config", "code"),
        default="config",
        help="what a new round improves: settings and rules, or the code of the parts (default: config)",
    )
    trace = commands.add_parser("trace", help="turn a run's trace into one HTML page")
    trace.add_argument("path", type=Path, help="a run directory or its trace.jsonl")
    return parser


def console(event: str, data: dict[str, Any]) -> None:
    """Short live output; the full record goes to the trace."""
    if event == "feature":
        print(f"\n▶ {data['id']}: {data['goal']}")
    elif event == "tool":
        mark = "✓" if data["ok"] else "✗"
        args = ", ".join(f"{k}={str(v)[:40]!r}" for k, v in data["arguments"].items() if k != "content")
        print(f"  {mark} {data['name']}({args})")
    elif event == "checks":
        print("  checks: " + ", ".join(f"{r['name']} {'ok' if r['ok'] else 'FAILED'}" for r in data["results"]))
    elif event == "review":
        print(f"  review: {data['verdict']}")
    elif event == "review_passthrough":
        print("  review: let through without approval")
    elif event == "checkpoint_lost":
        print(f"the saved step of the job cannot be read ({data['reason']}); going on from its record")
    elif event == "screen" and data["verdict"] != "clean":
        print(f"  screen: {data['tool']} {data['verdict']}")
    elif event == "limit":
        print(f"  limit: {data['detail']}")
    elif event == "crash":
        print(f"  ■ crash: {data['error']}")
    elif event == "stop":
        print(f"  ■ {data['status']} after {data['steps']} steps ({data['reason']})")


MAX_LINKS = 40
"""Links followed for one path: Linux opens nothing behind more."""


def folders_behind(path: Path) -> list[Path]:
    """Every folder a path lies in once links are followed, and every folder that holds a link on the way."""
    places: list[Path] = []
    here, steps = Path(), [*reversed(path.parts)]
    while steps:
        here = Path(os.path.normpath(here / steps.pop()))  # no link is left in here, so ".." can go by name
        names = (here, Path(os.path.normpath(here.absolute())))  # either can lead through a closed folder
        link = next((name for name in names if os.path.islink(name)), None)
        if link and len(places) < MAX_LINKS:
            places.append(link.parent)
            here = link.parent
            steps += reversed(link.readlink().parts)
    real = [Path(os.path.normpath(place.absolute())) for place in (*places, here)]
    return [p for r in real for p in (r, *r.parents)]


def same_folder(one: Path, other: Path) -> bool:
    try:
        return one.samefile(other)
    except OSError:  # one of them is missing or cannot be reached
        return False


def depends_on(path: Path, workspace: Path) -> bool:
    return any(same_folder(p, workspace) for p in folders_behind(path))


def folder_with_a_job(folders: Iterable[Path]) -> Path | None:
    """The first folder where a job has run or, without one, a folder that may not be looked at."""
    closed = None
    for folder in folders:
        try:
            if stat.S_ISREG(Job(folder).features_file.stat().st_mode):
                return folder
        except PermissionError:  # a job's commands can close its folder
            closed = folder
        except OSError:  # nothing is there
            continue
    return closed


def in_a_job(path: Path) -> bool:
    """Whether a job's commands could have changed what is at a path; prints an error if so."""
    job = folder_with_a_job(folders_behind(path))
    if job is None:
        return False
    print(
        f"error: {path} is in {job}, where a job has run or which cannot be looked at, so a job's commands could "
        "have changed it.\n"
        "Keep settings, task suites, traces and results in a folder outside and run harness from there. If no job is "
        f"open in {job} any more, check what is in it, links included, and delete {job / STATE_DIR}.",
        file=sys.stderr,
    )
    return True


def below_another_job(workspace: Path) -> bool:
    """Whether another job's commands could have prepared a workspace; prints an error if so."""
    own = Path(os.path.realpath(workspace))
    folders = (*folders_behind(workspace), *folders_behind(own))  # past a loop of links only the second is complete
    job = folder_with_a_job(p for p in folders if not same_folder(p, own))
    if job is None:
        return False
    print(
        f"error: {workspace} is below {job}, where a job has run or which cannot be looked at, or reached through a "
        "link there, so another job's commands could have prepared it.\n"
        "Use a copy of its files alone, without .git and .harness, in a folder outside. Or, if no job is open in "
        f"{job} any more, check what {workspace} holds, its own .git and .harness included, and delete "
        f"{job / STATE_DIR}.",
        file=sys.stderr,
    )
    return True


def settings() -> Config | None:
    """The settings to use, or None after an error message."""
    if CONFIG_FILE.exists() and in_a_job(CONFIG_FILE):
        return None
    try:
        return load_config()
    except (OSError, ValueError) as exc:
        print_invalid(CONFIG_FILE, exc)
        return None


def print_invalid(path: Path, exc: OSError | ValueError) -> None:
    for problem in problems(exc) if isinstance(exc, ValidationError) else [exc]:
        print(f"error: {path}: {problem}", file=sys.stderr)


def chat_models(
    config: Config, parts: Collection[Part]
) -> tuple[BaseChatModel, BaseChatModel | None, BaseChatModel | None] | None:
    """The models that sessions with these parts need, or None after an error message."""
    try:
        return session_models(config, parts)
    except MissingKeyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return None


def misplaced(workspace: Path, runs: Path) -> str | None:
    """What to change when the agent could reach the harness's settings or traces, else None."""
    if CONFIG_FILE.exists() and depends_on(CONFIG_FILE, workspace):
        return f"{CONFIG_FILE} is inside the workspace; keep it in a folder outside and run harness from there"
    if depends_on(runs, workspace):
        return f"the traces folder {runs} is inside the workspace; choose one outside it with --runs"
    return None


def upload(langfuse: Langfuse, trace: Path) -> None:
    """The job is over by now, so Ctrl-C ends only the upload."""
    try:
        langfuse.send(trace, [trace.parent.name])
    except KeyboardInterrupt:
        print(f"\nwarning: {trace} was not sent to Langfuse: stopped", file=sys.stderr)


def run(workspace: Path, tasks: list[Path], resume: bool, start_over: bool, runs: Path = Path("runs")) -> int:
    if below_another_job(workspace):
        return 2
    job = Job(workspace.resolve())
    if resume and not job.exists():
        print(f"error: no job in {workspace}; start one with --task", file=sys.stderr)
        return 2
    if not resume and not tasks:
        print("error: give at least one --task, or --resume", file=sys.stderr)
        return 2
    if problem := misplaced(job.root, runs):
        print(f"error: {problem}", file=sys.stderr)
        return 2
    if (config := settings()) is None or in_a_job(runs):
        return 2
    if (models := chat_models(config, config.harness.parts)) is None:
        return 2
    model, reviewer, screener = models
    meta = run_meta(config, version_in_use(config, job.root))
    if not resume:
        try:
            job.start([load_task(t) for t in tasks], start_over=start_over)
        except (SpecError, JobError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    langfuse = connect()
    tracer = Tracer(new_run_dir(runs, workspace.resolve().name), meta=meta)
    try:
        summary = run_job(job, config, model, reviewer=reviewer, screener=screener, emit=fan_out(console, tracer.emit))
    except (SandboxError, ToolError, JobError) as exc:  # not the agent's fault: no sandbox, or git or the disk refused
        if isinstance(exc, NotDiscardedError):
            work = (
                "Resuming tries again to discard them. If that fails too, put the workspace back to its last commit "
                "yourself."
            )
        else:
            work = "Its work so far is still in the workspace."
        print(f"trace: {write_html(tracer.path)}")
        print(
            f"error: {exc}\n"
            f"The feature is still open and this attempt does not count. {work} "
            "What the agent answered is in the trace; resuming repeats the step that failed.\n"
            f"resume later: harness run {workspace} --resume",
            file=sys.stderr,
        )
        if langfuse:
            upload(langfuse, tracer.path)
        return 1
    print(f"trace: {write_html(tracer.path)}")
    print("\n" + "\n".join(feature.outcome for feature in job.features()))
    if summary.left_for_person and not summary.remaining:
        print("to try one of these again: start a new job with its --task")
    if summary.paused:
        print(f"paused: {summary.paused}\nresume later: harness run {workspace} --resume")
    if langfuse:
        upload(langfuse, tracer.path)
    return 0 if not summary.left_for_person and not summary.remaining else 1


@tool
def add(a: int, b: int) -> int:
    """Add two integers and return the sum."""
    return a + b


def tool_check(model: BaseChatModel, *, repair: bool) -> str | None:
    """None if the model calls a tool when asked to, else what went wrong. `repair` as `ToolRepair` does in a run."""
    reply = model.bind_tools([add]).invoke("Use the add tool to add 2 and 3.")
    if repair:
        reply = repaired(reply, {add.name})
    calls = [c for c in reply.tool_calls if c["name"] == add.name]
    if not calls:
        answer = reply.text.strip()[:200] or "(empty reply)"
        return f"the model answered in text instead of calling the tool: {answer}"
    error = argument_error(reply, calls[0])
    if error or not {"a", "b"} <= calls[0]["args"].keys():
        return f"the model called the tool with unusable arguments: {error or calls[0]['args']}"
    return None


def ping() -> int:
    if (config := settings()) is None:
        return 2
    failed = no_tool_call = False
    for role, table in config.models.items():
        try:
            problem = tool_check(role_model(config, role), repair="ToolRepair" in config.harness.parts)
            no_tool_call |= problem is not None
        except Exception as exc:  # whatever is wrong with one role, the others are still checked
            problem = str(exc) or type(exc).__name__
        line = f"{role} · {table.provider} · {table.model}"
        if problem is None:
            print(f"{line}: ✓")
            continue
        failed = True
        key = (table.api_key() or "").strip()  # a provider may quote the key it refused
        problem = redact(problem, [key] if key else [])
        print(f"{line}: ✗ {' '.join(problem.split())}", file=sys.stderr)
    if no_tool_call:
        print("The agent works only through tools: pick a model that supports tool calling.", file=sys.stderr)
    return 1 if failed else 0


def names_in(value: str) -> list[str] | None:
    return [v.strip() for v in value.split(",") if v.strip()] or None


def show_run(o: Outcome) -> None:
    mark, grade = "✓" if o.passed else "✗", f" · judge: {o.grade}" if o.grade else ""
    print(f"  {mark} {o.config:<12} {o.task:<20} {o.steps:>3} steps {o.seconds:>6.0f}s  {o.detail}{grade}")


def has_references(suite: Suite, tasks: list[str] | None) -> bool:
    """Whether the judge has something to grade."""
    return any(suite.research_grader(task.id).reference for task in suite.tasks(tasks) if task.kind == "research")


def evaluate(args: argparse.Namespace) -> int:
    suite_path = args.suite or Path("practice/hard" if args.split else "practice/easy")
    paths = (suite_path, args.configs, args.runs, args.results)
    if (config := settings()) is None or any(in_a_job(path) for path in paths):
        return 2
    try:
        suite = load_suite(suite_path)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    try:
        configs = load_configs(args.configs, config.harness, names_in(args.only))
    except (OSError, ValueError) as exc:
        print_invalid(args.configs, exc)
        return 2
    try:
        tasks = suite.splits().get(args.split, []) if args.split else names_in(args.tasks)
    except (OSError, ValueError) as exc:
        print_invalid(suite.root / "splits.toml", exc)
        return 2
    if args.split and not tasks:
        print(f"error: {suite.root / 'splits.toml'}: there are no tasks in {args.split}", file=sys.stderr)
        return 2
    if (models := chat_models(config, {part for c in configs for part in c.harness.parts})) is None:
        return 2
    model, reviewer, screener = models
    try:
        judge_model = role_model(config, "judge") if has_references(suite, tasks) else None
    except (MissingKeyError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    meta = run_meta(config, version_in_use(config, suite.workspace)) | ({"split": args.split} if args.split else {})
    out = eval_dir(args.runs, config.model().model)
    print(f"{len(configs)} configs × {len(suite.tasks(tasks))} tasks × {args.repeat} · traces in {out}")

    finished: list[Outcome] = []

    def report(ending: str, nothing_finished: int) -> int:
        results = None
        if finished or not ending:  # written before anything is printed: the terminal may be gone
            results = write_results(finished, meta, args.results, args.workers)
        if ending:
            print(f"\n{ending}")
        if results is None:
            return nothing_finished
        print(f"\nresults: {results}")
        return 0

    return until_stopped(
        lambda: run_eval(
            suite,
            configs,
            config,
            model,
            out,
            tasks,
            args.repeat,
            reviewer=reviewer,
            screener=screener,
            judge_model=judge_model,
            progress=show_run,
            workers=args.workers,
            outcomes=finished,
            meta=meta,
        ),
        report,
        finished,
        args.workers,
    )


def run_study(args: argparse.Namespace) -> int:
    paths = (args.suite, args.configs, args.models_file, args.runs, args.results)
    if (config := settings()) is None or any(in_a_job(path) for path in paths):
        return 2
    names = list(dict.fromkeys(names_in(args.models) or []))
    file = args.models_file
    try:
        found = load_models(file, names, config)
        file = args.configs
        configs = {name: load_configs(file, own.harness, names_in(args.only)) for name, own in found.items()}
        file = args.suite
        suite = load_suite(file)
        tasks = suite.splits()[args.split]
    except (OSError, ValueError) as exc:
        print_invalid(file, exc)
        return 2
    if not names or not tasks or not all(configs.values()):
        print("error: there is nothing to run: check --models, --only and --split", file=sys.stderr)
        return 2
    used = {part for each in configs.values() for c in each for part in c.harness.parts}
    judged = has_references(suite, tasks)
    roles: list[Role] = ["worker"]
    roles += ["reviewer"] if "Reviewer" in used else []
    roles += ["screener"] if "Screener" in used else []
    roles += ["judge"] if judged else []
    unknown = sorted({model for own in found.values() for model in unpriced(own, roles)})
    if unknown and args.limit_usd is not None:
        print(f"error: --limit-usd needs a price in harness.toml for {', '.join(unknown)}", file=sys.stderr)
        return 2
    for role in roles[1:]:
        if role not in config.models:
            print(f"note: every model is its own {role}, as harness.toml has no [models.{role}]")
    models = {}
    try:
        for name, own in found.items():
            parts = {part for c in configs[name] for part in c.harness.parts}
            models[name] = (*session_models(own, parts), role_model(own, "judge") if judged else None)
    except (MissingKeyError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    version = version_in_use(config, suite.workspace)
    metas = {name: {**run_meta(own, version), "split": args.split} for name, own in found.items()}
    outcomes: dict[str, list[Outcome]] = {name: [] for name in names}
    finished: list[Outcome] = []
    each = next(iter(configs.values()))
    limit = Limit(args.limit_usd, len(names) * len(each) * len(tasks) * args.repeat, args.workers)
    out = eval_dir(args.runs, "study")
    print(f"{len(names)} models × {len(each)} configs × {len(tasks)} tasks × {args.repeat} · traces in {out}-<model>")

    def count(outcome: Outcome) -> None:
        finished.append(outcome)
        show_run(outcome)
        limit.add(outcome)

    def work() -> None:
        for name, (model, reviewer, screener, judge_model) in models.items():
            print(name)
            run_eval(
                suite,
                configs[name],
                found[name],
                model,
                out.with_name(f"{out.name}-{name}"),
                tasks,
                args.repeat,
                reviewer=reviewer,
                screener=screener,
                judge_model=judge_model,
                progress=count,
                workers=args.workers,
                outcomes=outcomes[name],
                starting=limit.start,
                meta=metas[name],
            )

    def report(ending: str, nothing_finished: int) -> int:
        if not finished:
            print(f"\n{ending}")
            return nothing_finished
        text = study_text(
            each,
            {name: [o for o in found if o not in limit.cut_short] for name, found in outcomes.items()},
            metas,
            tasks=len(tasks),
            repeat=args.repeat,
            workers=args.workers,
            ending=ending,
            command=study_command(args, names),
        )
        path = write_study(text, names, args.results)  # before anything is printed: the terminal may be gone
        if ending:
            print(f"\n{ending}")
        print(f"\nresults: {path}")
        return 0

    return until_stopped(work, report, finished, args.workers)


def study_command(args: argparse.Namespace, names: list[str]) -> str:
    """The command that repeats the study, without the paths."""
    parts = ["harness study --models", ",".join(names), "--split", args.split, "--repeat", str(args.repeat)]
    if args.only:
        parts += ["--only", args.only]
    if args.limit_usd is not None:
        parts += ["--limit-usd", f"{args.limit_usd:g}"]
    return " ".join([*parts, "--workers", str(args.workers)])


def until_stopped(
    work: Callable[[], object], report: Callable[[str, int], int], finished: list[Outcome], workers: int
) -> int:
    """Run an eval and report what it finished, also when it is stopped.

    `report(ending, status)` gets how it was stopped, or "", and the exit code for that; it returns the exit code.
    """
    # with one worker the exception ends the work itself, where Python may lose it: a second one must still count
    with stopped_once() if workers > 1 else contextlib.nullcontext():
        try:
            work()
        except KeyboardInterrupt:
            ending = f"stopped after {len(finished)} runs"
            if workers == 1:
                return report(ending, 130)
            status = 1
            try:
                status = report(ending, 130)
                sys.stdout.flush()
            except Exception:
                traceback.print_exc()
            finally:
                os._exit(status)  # Python itself would wait for the threads that are still in a model call
        except EvalStopped as exc:
            return report(f"paused after {len(finished)} runs: {exc}", 1)
        return report("", 0)


def calibrate(args: argparse.Namespace) -> int:
    paths = (args.candidates, args.hard, args.configs, args.runs, args.data)
    if (config := settings()) is None or any(in_a_job(path) for path in paths):
        return 2
    try:
        hard = Suite(args.hard)  # the first tasks to join it make its folders
        hard.splits()
        bare = load_configs(args.configs, config.harness, ["bare"])
        candidates = Suite(args.candidates, hard.workspace)
        tasks = candidates.tasks(named := names_in(args.tasks))
        args.data.read_text()
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    unknown = [name for name in named or [] if name not in {task.id for task in tasks}]
    if not tasks or unknown or not bare:
        which = ", ".join(unknown) or "tasks"
        missing = f"no {which} in {args.candidates}" if bare else f'no configuration "bare" in {args.configs}'
        print(f"error: {missing}", file=sys.stderr)
        return 2
    if (models := chat_models(config, set(bare[0].harness.parts))) is None:
        return 2
    model, reviewer, screener = models
    runner = make_runner(config.sandbox)
    try:
        with tempfile.TemporaryDirectory() as scratch:
            wrong = unusable(candidates, tasks, hard, runner, Path(scratch))
    except SandboxError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for name, problem in wrong.items():
        print(f"{name}: not tried: {problem}")
    if not (usable := [task.id for task in tasks if task.id not in wrong]):
        return 1

    meta = run_meta(config, version_in_use(config, hard.workspace))
    finished: list[Outcome] = []

    def judge(ending: str, status: int) -> int:
        dollars = total(finished, "dollars")
        print("cost: not known" if dollars is None else f"cost: ${dollars:.2f}")
        judged = {found.task for found in calibrations(finished, args.repeat)}
        if ending:
            left = ",".join(task for task in usable if task not in judged)
            print(ending + (f"; not judged yet: --tasks {left}" if left else ""))
        settle(finished, args.repeat, candidates, hard, args.split, args.data, meta, show_calibration)
        return status

    return until_stopped(
        lambda: run_eval(
            candidates,
            bare,
            config,
            model,
            eval_dir(args.runs, config.model().model),
            usable,
            args.repeat,
            runner,
            reviewer=reviewer,
            screener=screener,
            progress=show_run,
            workers=args.workers,
            outcomes=finished,
            meta=meta,
        ),
        judge,
        finished,
        args.workers,
    )


def show_calibration(found: Calibration, outcome: str) -> None:
    early = f", {found.stopped} stopped early" if found.stopped else ""
    print(f"{found.task}: passed {found.passed} of {found.runs}{early}: {outcome}")


def gen_task(kind: GeneratedKind, seed: int, role: Role, project: Path, out: Path) -> int:
    if (config := settings()) is None or in_a_job(project) or in_a_job(out):
        return 2
    spending = Spending(config.prices)
    try:
        model = role_model(config, role)
        candidate = generate(
            kind,
            seed,
            model,
            Suite(out, project),
            make_runner(config.sandbox),
            record=lambda reply: spending.record(model, reply),
        )
    except (MissingKeyError, NoProjectError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except (NoCandidateError, ModelError, SandboxError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        if spending.dollars is None:
            print("cost: not known (is the model in [prices] of harness.toml?)")
        elif spending.dollars:
            print(f"cost: ${spending.dollars:.2f}")
    print(f"{candidate.task.id}: {candidate.task.goal}")
    print(f"written to {out} on try {candidate.tries}")
    return 0


def learn(runs: Path, workspace: Path | None, min_runs: int) -> int:
    if in_a_job(runs) or (workspace and below_another_job(workspace)):
        return 2
    workspace = workspace and workspace.resolve()  # the folder that was checked, whatever its links do later
    # an eval keeps each run's workspace next to its trace; files in there are the agent's
    traces = sorted(p for p in runs.rglob("trace.jsonl") if "workspace" not in p.relative_to(runs).parts)
    if not traces:
        print(f"no traces under {runs}", file=sys.stderr)
        return 2
    report = analyse(traces)
    out = runs / "failures.md"
    out.write_text(failures_markdown(report, runs))
    print(f"{report.runs} runs, {report.failed_runs} did not finish · {out}")
    found = proposals(report, min_runs)
    if not found:
        print("no repeated failures with a known fix")
        return 0
    if workspace is None:
        for category, count, rule in found:
            print(f"  [{category}, {count} runs] {rule}")
        print("pass --workspace to add accepted rules to its AGENTS.md")
        return 0
    try:
        added = accept_lessons(report, workspace, min_runs=min_runs)
    except ToolError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"added {len(added)} rule(s) to {workspace / 'AGENTS.md'}")
    return 0


def show_versions(names: list[str]) -> int:
    if not names:
        status = 0
        for name in version_names():
            try:
                record = load_version(name).record
            except (OSError, ValueError) as exc:
                print_invalid(Path(name), exc)
                status = 2
                continue
            waiting = "the start" if name == FIRST else "not approved"
            approval = f"approved by {record.approved_by}" if record.approved_by else waiting
            print(f"{name} · {record.when} · {approval} · {record.changed}")
        return status
    if len(names) != 2:
        print("error: name two versions to compare, or none to list them all", file=sys.stderr)
        return 2
    try:
        print(diff(*names) or "no difference")
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


def improve(args: argparse.Namespace, lab: Lab) -> int:
    if in_a_job(lab.root):
        return 2
    if args.history:
        return show_history(lab)
    workers = 1
    if not (args.stop or args.status):  # these two work whatever is in the files
        file = lab.root / "improve.toml"
        try:
            workers = load_settings(file).round.workers
            file = lab.settings
            parse_config(file.read_text(), env={})  # in a round only the file counts, as it is what gets measured
        except (OSError, ValueError) as exc:
            print_invalid(file, exc)
            return 2
    bench = Bench(lab, lab.round_folder().name, eval_models, workers, show_run)
    steps = Steps(lab, bench, lambda config: role_model(config, "improver"), args.study, console, args.level)
    try:
        if args.status:
            show_round(status(steps))
            return 0
        with only_one(lab.runs), stopped_once():
            if args.stop:
                found = stop(steps)
                print(f"{found.round} is over: {found.state['ended']}")
                return 0
            decision = None
            if args.approve or args.reject:
                proposal, reason = args.reject or (args.approve, "")
                decision = Decision(proposal, bool(args.approve), person(lab.root), reason)
            show_round(go_on(steps, decision))
        return 0
    except KeyboardInterrupt:
        print(f"\nstopped\n{next_step(steps)}", file=sys.stderr)
        sys.stdout.flush()
        os._exit(130)  # Python itself would wait for the threads that are still in a model call
    except (EvalStopped, ModelError, RoundError, JobError, MissingKeyError, SandboxError, ValueError) as exc:
        print(f"error: {exc}\n{next_step(steps)}", file=sys.stderr)
        return 1


def next_step(steps: Steps) -> str:
    try:
        started = status(steps) is not None
    except JobError:  # what is saved can't be read, which may be the very error to report
        started = True
    if started:
        return "The round stays where it is; go on with: harness improve"
    return f"No round has started; start one with: harness improve --level {steps.level} --study {steps.study}"


def show_history(lab: Lab) -> int:
    if not (found := entries(lab.past())):
        print("no version was tried yet")
        return 0
    print(as_table(found))
    path = lab.root / "results/rounds.svg"
    path.write_text(chart(found))
    print(f"\nchart: {path}")
    return 0


def eval_models(config: Config) -> dict[str, BaseChatModel | None]:
    model, reviewer, screener = session_models(config, config.harness.parts)
    return {"model": model, "reviewer": reviewer, "screener": screener, "judge_model": role_model(config, "judge")}


def person(root: Path) -> str:
    """Whose decision it is, as git knows them."""
    known = user_identity(root)  # not `git config`, which would find the harness's own name
    return known[1].removeprefix("user.name=") if known else getpass.getuser()


def show_cost(cost: Cost) -> str:
    dollars = "unknown cost" if cost.dollars is None else f"${cost.dollars:.2f}"
    return f"{dollars} in {cost.minutes:.0f} min"


def show_round(found: Status | None) -> None:
    if not found:
        print("no round in progress; start one with: harness improve")
        return
    state = found.state
    print(f"\n{found.round} · started {state['started']} with {state['version']} · recipe {state['recipe']}")
    print("spent: " + ", ".join(f"{part} {show_cost(cost)}" for part, cost in found.spent.items()))
    if (tried := state["tried"]) and (result := state["verdict"]):
        print(f"{tried['name']} was {'kept' if result['kept'] else 'rolled back'}: {'; '.join(result['reasons'])}")
        if state["written"] and is_code(state):
            print(f"it is in the local branch {branch_name(tried['name'])}; nothing was pushed")
            print(f"results/rounds/{found.round}.md describes it and says how to open the pull request")
    elif tried:
        print(f"{tried['name']} is approved and not measured yet")
    if found.waiting:
        proposal = found.waiting["id"]
        print(f"\nThe improver proposes {found.waiting['what']}.\n\n{found.waiting['text']}\n")
        print(
            f'Nothing happens until you decide: harness improve --approve {proposal}, or --reject {proposal} "<reason>"'
        )
    elif state["ended"]:
        print(f"the round is over: {state['ended']}")
    else:
        print("go on with: harness improve")


def main(argv: Sequence[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)  # show progress live, also when piped to a file
    for number in STOP_SIGNALS:  # each ends the harness like Ctrl-C, or its commands would go on without it
        if signal.getsignal(number) is signal.SIG_DFL:  # `nohup` ignores one
            signal.signal(number, signal.default_int_handler)
    args = build_parser().parse_args(argv)
    if args.command == "ping":
        return ping()
    if args.command == "run":
        try:
            return run(args.workspace, args.task, args.resume, args.start_over, args.runs)
        except KeyboardInterrupt:
            job = Job(args.workspace)
            resume = (
                f"; resume later: harness run {args.workspace} --resume" if job.exists() and job.next_open() else ""
            )
            print(f"\nstopped{resume}", file=sys.stderr)
            return 130
    if args.command == "eval":
        return evaluate(args)
    if args.command == "study":
        return run_study(args)
    if args.command == "gen-tasks":
        return gen_task(args.kind, args.seed, args.generator, args.project, args.out)
    if args.command == "calibrate":
        return calibrate(args)
    if args.command == "lessons":
        return learn(args.runs, args.workspace, args.min_runs)
    if args.command == "improve":
        return improve(args, Lab())
    if args.command == "versions":
        return show_versions(args.names)
    if args.command == "trace":
        path = args.path / "trace.jsonl" if args.path.is_dir() else args.path
        if not path.is_file():
            print(f"error: no trace at {path}", file=sys.stderr)
            return 2
        if in_a_job(path):
            return 2
        records = read_trace(path)
        summary = summarize_trace(records)
        out = write_html(path, records=records, summary=summary)
        print(summary.line())
        print(out)
        return 0
    build_parser().print_help()
    return 0
