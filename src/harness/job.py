"""Jobs: features worked through one by one, and the state that outlives a session: feature list and notes.

The agent never touches these files (see `PROTECTED` in tools/files.py). Only the harness marks a
feature as passed, and only after its checks pass, so a session can't talk its way to "done".
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from langchain_core.language_models import BaseChatModel
from pydantic import BaseModel, TypeAdapter

from harness.agent import Emit, RunResult, run_session
from harness.config import Config
from harness.cost import Spending
from harness.parts.check_gate import CHECKS_FAILED
from harness.repo import (
    KEEP_OUT_OF_NESTED,
    STATE_DIR,
    JobError,
    commit,
    discard_changes,
    ensure_repo,
    git,
    recent_commits,
    refuse_uncommitted_work,
)
from harness.task import TaskSpec
from harness.tools.files import Workspace
from harness.tools.shell import Runner


class Feature(TaskSpec):
    passes: bool = False
    attempts: int = 0


FEATURES = TypeAdapter(list[Feature])


@dataclass
class Job:
    root: Path

    @property
    def state(self) -> Path:
        return self.root / STATE_DIR

    @property
    def features_file(self) -> Path:
        return self.state / "features.json"

    @property
    def progress_file(self) -> Path:
        return self.state / "progress.md"

    def exists(self) -> bool:
        return self.features_file.is_file()

    def start(self, specs: list[TaskSpec], *, start_over: bool = False) -> None:
        if not start_over and self.exists() and self.next_open():
            raise JobError(f"{self.root} has an unfinished job; continue with --resume or replace it with --start-over")
        refuse_uncommitted_work(self.root)
        ensure_repo(self.root)
        self.state.mkdir(exist_ok=True)
        self.save([Feature(**s.model_dump()) for s in specs])
        self.progress_file.write_text("# Progress\n")

    def features(self) -> list[Feature]:
        return FEATURES.validate_json(self.features_file.read_text())

    def save(self, features: list[Feature]) -> None:
        self.features_file.write_text(FEATURES.dump_json(features, indent=2).decode() + "\n")

    def next_open(self) -> Feature | None:
        return next((f for f in self.features() if not f.passes), None)

    def update(self, feature_id: str, *, passed: bool) -> None:
        features = self.features()
        for f in features:
            if f.id == feature_id:
                f.attempts += 1
                f.passes = f.passes or passed
        self.save(features)

    def note(self, feature_id: str, status: str, text: str) -> None:
        stamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M")
        with self.progress_file.open("a") as fh:
            fh.write(f"\n## {stamp} · {feature_id} · {status}\n{text.strip() or '(no summary)'}\n")

    def recent_notes(self, count: int = 3) -> str:
        if not self.progress_file.is_file():
            return ""
        entries = self.progress_file.read_text().split("\n## ")[1:]
        return "\n\n".join(f"## {e.strip()}" for e in entries[-count:])


class JobSummary(BaseModel):
    passed: list[str] = []
    failed: list[str] = []
    remaining: list[str] = []
    paused: str = ""
    """Why the job stopped early without failing (a provider's rate limit); resume it later."""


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
    resets, spending = 0, Spending(config.prices)
    while (feature := job.next_open()) is not None:
        emit("feature", {"id": feature.id, "goal": feature.goal})
        context = memory_context(job) if config.harness.memory else ""
        result = session(
            feature,
            ws,
            config,
            model,
            reviewer=reviewer,
            runner=runner,
            extra_context=context,
            emit=emit,
            spending=spending,
        )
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
        resets, spending = 0, Spending(config.prices)  # the limits are per feature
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
