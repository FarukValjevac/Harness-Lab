"""Assemble one agent session from the configured harness parts, and run a job feature by feature."""

from collections.abc import Callable
from typing import Any

from harness.agent import Emit, Limits, RunResult, run_agent
from harness.checks import check_after_edit, checks_gate, standard_checks
from harness.config import Config
from harness.guides import TaskSpec, doc_tool, system_prompt, task_prompt
from harness.job import Job, JobSummary, commit, discard_changes, git, recent_commits
from harness.model import Model
from harness.reviewer import all_gates, reviewer_gate, workspace_diff
from harness.tools import Toolbox
from harness.tools.files import Workspace, file_tools
from harness.tools.shell import Runner, command_tool, make_runner


def memory_context(job: Job) -> str:
    notes, commits = job.recent_notes(), recent_commits(job.root)
    pending = git(job.root, "status", "--short").stdout.strip()
    parts = []
    if notes:
        parts.append(f"## Notes from earlier sessions\n{notes}")
    if commits:
        parts.append(f"## Recent commits\n{commits}")
    if pending:
        parts.append(f"## Uncommitted work in progress (from the previous session)\n{pending}")
    return "\n\n".join(parts)


def run_session(
    spec: TaskSpec,
    ws: Workspace,
    config: Config,
    model: Model,
    *,
    runner: Runner | None = None,
    extra_context: str = "",
    emit: Emit = lambda *_: None,
) -> RunResult:
    h = config.harness
    runner = runner or make_runner(config.sandbox)
    checks = standard_checks(h.checks, ws, runner) if spec.kind == "code" else []
    tools = [*file_tools(ws), command_tool(ws, runner, config.sandbox)]
    if h.guides:
        tools.append(doc_tool(ws))
    if h.check_after_edit:
        tools = check_after_edit(tools, checks)

    def on_checks(results: list[Any]) -> None:
        emit("checks", {"results": [{"name": r.name, "ok": r.ok, "report": r.report} for r in results]})

    gate = all_gates(
        checks_gate(checks, on_checks) if checks else None,
        reviewer_gate(
            model,
            spec.kind,
            task_prompt(spec),
            lambda _: workspace_diff(ws),
            h.review_rounds,
            lambda r: emit("review", {"verdict": r.verdict, "reasons": r.reasons}),
        )
        if h.reviewer
        else None,
    )
    task = task_prompt(spec) + (f"\n\n{extra_context}" if extra_context else "")
    return run_agent(
        task,
        model=model,
        tools=Toolbox(tools),
        system=system_prompt(ws, spec.kind, h.guides),
        limits=Limits(
            max_steps=h.max_steps,
            max_seconds=h.max_minutes * 60,
            reset_at_tokens=int(h.context_tokens * h.reset_at) if h.context_reset else None,
        ),
        gate=gate,
        emit=emit,
    )


def run_job(
    job: Job,
    config: Config,
    model: Model,
    *,
    session: Callable[..., RunResult] = run_session,
    runner: Runner | None = None,
    emit: Emit = lambda *_: None,
) -> JobSummary:
    """Work through open features until all pass or one fails. Resumable: state lives in `.harness/`."""
    ws = Workspace(job.root)
    summary = JobSummary()
    resets = 0
    while (feature := job.next_open()) is not None:
        emit("feature", {"id": feature.id, "goal": feature.goal})
        context = memory_context(job) if config.harness.memory else ""
        result = session(feature, ws, config, model, runner=runner, extra_context=context, emit=emit)
        if result.status == "reset" and resets < config.harness.max_resets:
            resets += 1  # keep the work in progress; the next session starts from the handoff note
            job.note(feature.id, f"handoff after a context reset ({resets}/{config.harness.max_resets})", result.answer)
            continue
        resets = 0
        passed = result.ok
        job.update(feature.id, passed=passed)
        job.note(feature.id, "passed" if passed else f"stopped ({result.status}: {result.reason})", result.answer)
        if passed:
            commit(job.root, f"feat({feature.id}): {feature.goal}")
            summary.passed.append(feature.id)
            continue
        discard_changes(job.root)
        summary.failed.append(feature.id)
        break
    summary.remaining = [f.id for f in job.features() if not f.passes and f.id not in summary.failed]
    return summary
