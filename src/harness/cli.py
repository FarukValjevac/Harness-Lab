"""Command-line entry point: `harness <command>`."""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from harness import __version__
from harness.config import load_config
from harness.guides import SpecError, load_task
from harness.job import Job
from harness.model import ModelError, create_model
from harness.session import run_job
from harness.trace import Tracer, fan_out, new_run_dir, write_html


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="harness",
        description="Run a coding or research agent inside a harness of guides, checks and memory.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="<command>")
    commands.add_parser("ping", help="check that the configured model answers")
    run = commands.add_parser("run", help="run the agent on a workspace until its features pass")
    run.add_argument("workspace", type=Path, help="the directory the agent works in")
    run.add_argument("--task", type=Path, action="append", default=[], help="task spec (.toml); repeat for more")
    run.add_argument("--resume", action="store_true", help="continue the job already in the workspace")
    run.add_argument("--runs", type=Path, default=Path("runs"), help="where traces are written (default: runs/)")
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
    elif event == "stop":
        print(f"  ■ {data['status']} after {data['steps']} steps ({data['reason']})")


def run(workspace: Path, tasks: list[Path], resume: bool, runs: Path = Path("runs")) -> int:
    job = Job(workspace.resolve())
    if resume and not job.exists():
        print(f"error: no job in {workspace}; start one with --task", file=sys.stderr)
        return 2
    if not resume:
        if not tasks:
            print("error: give at least one --task, or --resume", file=sys.stderr)
            return 2
        try:
            job.start([load_task(t) for t in tasks])
        except SpecError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    config = load_config()
    tracer = Tracer(new_run_dir(runs, workspace.resolve().name))
    summary = run_job(job, config, create_model(config.model), emit=fan_out(console, tracer.emit))
    print(f"trace: {write_html(tracer.path)}")
    print(f"\npassed: {summary.passed or '-'}  failed: {summary.failed or '-'}  remaining: {summary.remaining or '-'}")
    return 0 if not summary.failed and not summary.remaining else 1


def ping() -> int:
    config = load_config()
    print(f"{config.model.provider} · {config.model.model} · {config.model.url()}")
    try:
        reply = create_model(config.model).chat([{"role": "user", "content": "Reply with the word OK."}])
    except ModelError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"model says: {reply.content.strip()[:200]}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "ping":
        return ping()
    if args.command == "run":
        return run(args.workspace, args.task, args.resume, args.runs)
    if args.command == "trace":
        path = args.path / "trace.jsonl" if args.path.is_dir() else args.path
        if not path.is_file():
            print(f"error: no trace at {path}", file=sys.stderr)
            return 2
        print(write_html(path))
        return 0
    build_parser().print_help()
    return 0
