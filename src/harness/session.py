"""Assemble one agent session from the configured harness parts, and run a job feature by feature."""

from collections.abc import Callable

import httpx
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import StructuredTool

from harness.agent import Emit, Gate, Limits, RunResult, run_agent
from harness.checks import CHECKS_FAILED, CheckResult, check_after_edit, checks_gate, standard_checks
from harness.citations import citation_gate
from harness.config import Config
from harness.cost import call_record
from harness.guides import TaskSpec, doc_tool, system_prompt, task_prompt
from harness.job import KEEP_OUT_OF_NESTED, Job, JobSummary, commit, discard_changes, git, recent_commits
from harness.reviewer import Review, all_gates, reviewer_gate, workspace_diff
from harness.tools.files import Workspace, file_tools
from harness.tools.shell import Runner, command_tool, make_runner
from harness.tools.web import PageCache, web_tools


def memory_context(job: Job) -> str:
    notes, commits = job.recent_notes(), recent_commits(job.root)
    pending = git(job.root, "status", "--short", KEEP_OUT_OF_NESTED).stdout.strip()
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
    model: BaseChatModel,
    *,
    reviewer: BaseChatModel | None = None,
    runner: Runner | None = None,
    web_client: httpx.Client | None = None,
    extra_context: str = "",
    emit: Emit = lambda *_: None,
) -> RunResult:
    h = config.harness

    def on_checks(results: list[CheckResult]) -> None:
        emit("checks", {"results": [{"name": r.name, "ok": r.ok, "report": r.report} for r in results]})

    tools: list[StructuredTool]
    check_gate: Gate | None
    work: Callable[[str], str]
    if spec.kind == "research":
        cache = PageCache()
        tools = web_tools(cache, web_client)
        check_gate = citation_gate(cache, on_checks) if "citations" in h.checks else None

        def work(answer: str) -> str:
            return answer  # the reviewer reads the answer itself
    else:
        runner = runner or make_runner(config.sandbox)
        checks = standard_checks([c for c in h.checks if c != "citations"], ws, runner)
        tools = [*file_tools(ws), command_tool(ws, runner, config.sandbox)]
        if h.check_after_edit:
            tools = check_after_edit(tools, checks)
        check_gate = checks_gate(checks, on_checks) if checks else None

        def work(answer: str) -> str:
            return workspace_diff(ws)

    if h.guides and spec.kind == "code":
        tools.append(doc_tool(ws))

    review_model = reviewer or model

    def on_review(review: Review) -> None:
        call = call_record(review_model, review.reply, config.prices) if review.reply else None
        emit("review", {"verdict": review.verdict, "reasons": review.reasons, "call": call})

    def on_passthrough() -> None:
        emit("review_passthrough", {"rounds": h.review_rounds})

    review_gate = (
        reviewer_gate(review_model, spec.kind, task_prompt(spec), work, h.review_rounds, on_review, on_passthrough)
        if h.reviewer
        else None
    )
    task = task_prompt(spec) + (f"\n\n{extra_context}" if extra_context else "")
    return run_agent(
        task,
        model=model,
        tools=tools,
        system=system_prompt(ws, spec.kind, h.guides),
        limits=Limits(
            max_steps=h.max_steps,
            max_seconds=h.max_minutes * 60,
            reset_at_tokens=int(h.context_tokens * h.reset_at) if h.context_reset else None,
        ),
        gate=all_gates(check_gate, review_gate),  # cheap, deterministic checks first
        emit=emit,
        prices=config.prices,
    )


def save_research(job: Job, feature: TaskSpec, answer: str) -> None:
    path = Workspace(job.root).resolve(f"research/{feature.id}.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# {feature.goal}\n\n{answer.strip()}\n")


def run_job(
    job: Job,
    config: Config,
    model: BaseChatModel,
    *,
    reviewer: BaseChatModel | None = None,
    session: Callable[..., RunResult] = run_session,
    runner: Runner | None = None,
    emit: Emit = lambda *_: None,
) -> JobSummary:
    """Work through open features until all pass or one fails. Resumable: state lives in `.harness/`.

    The reviewer uses the worker's model unless `reviewer` is given.
    """
    ws = Workspace(job.root)
    summary = JobSummary()
    resets = 0
    while (feature := job.next_open()) is not None:
        emit("feature", {"id": feature.id, "goal": feature.goal})
        context = memory_context(job) if config.harness.memory else ""
        result = session(feature, ws, config, model, reviewer=reviewer, runner=runner, extra_context=context, emit=emit)
        if result.status == "rate_limited":  # not the agent's fault: no attempt counted, resume later
            discard_changes(job.root)
            job.note(feature.id, "paused (rate limit)", f"{result.reason}\nResume the job later with --resume.")
            summary.paused = result.reason
            break
        if result.status == "reset" and resets < config.harness.max_resets:
            resets += 1  # the next session starts from the handoff note
            facts = "Harness: this feature is NOT done yet; the checks have not passed."
            if result.last_feedback:
                facts += f" Last time the work was sent back because:\n{result.last_feedback[:600]}"
            if result.last_feedback.startswith(CHECKS_FAILED):
                discard_changes(job.root)  # don't hand broken code to the next session
                facts += "\nThe unfinished changes broke the checks and were discarded: start again from clean code."
            job.note(
                feature.id,
                f"handoff after a context reset ({resets}/{config.harness.max_resets})",
                f"{result.answer}\n\n{facts}",
            )
            continue
        resets = 0
        passed = result.ok
        if passed and feature.kind == "research":
            save_research(job, feature, result.answer)  # first, so a feature only passes with its answer saved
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
