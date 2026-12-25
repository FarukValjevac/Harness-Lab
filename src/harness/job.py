"""Jobs: a LangGraph graph that hands features to fresh workers one by one, and the record that outlives a session.

The agent never touches the record, a feature list and notes (see `PROTECTED` in tools/files.py). Only the
harness marks a feature as passed, and only after its checks pass, so a session can't talk its way to "done".
"""

import re
import traceback
from collections.abc import Callable
from contextlib import suppress
from contextvars import Context
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, Literal, TypedDict, cast

from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import StateSnapshot
from pydantic import BaseModel, TypeAdapter

from harness.agent import CRASH, Emit, RunResult, run_session
from harness.checkpoint import damage, delete_checkpoint, open_checkpoint
from harness.config import Config
from harness.cost import Spending
from harness.parts.budget import Budget
from harness.parts.check_gate import CHECKS_FAILED
from harness.parts.tools import SandboxError
from harness.repo import (
    KEEP_OUT_OF_NESTED,
    RULES_DIR,
    STATE_DIR,
    JobError,
    changed_paths,
    commit,
    discard_changes,
    ensure_repo,
    git,
    keep_rules,
    last_commit,
    recent_commits,
    refuse_uncommitted_work,
    work_tree,
)
from harness.task import TaskSpec
from harness.tools.files import Workspace
from harness.tools.shell import Runner


class Feature(TaskSpec):
    passes: bool = False
    attempts: int = 0
    left_for_person: bool = False
    failure: str = ""
    """Why the last attempt failed."""

    @property
    def open(self) -> bool:
        return not self.passes and not self.left_for_person

    @property
    def outcome(self) -> str:
        """One line for the person who runs the job."""
        attempts = f"{self.attempts} attempt{'' if self.attempts == 1 else 's'}"
        if self.passes:
            return f"{self.id}: passed after {attempts}"
        if self.left_for_person:
            return f"{self.id}: left for a person after {attempts} ({self.failure})"
        return f"{self.id}: open after {attempts} ({self.failure})" if self.failure else f"{self.id}: open"


FEATURES = TypeAdapter(list[Feature])
NOTE_START = re.compile(r"\n## (?=\d{4}-\d\d-\d\d \d\d:\d\d · )")
"""A note may quote reports with headings of their own."""
PAUSES = {"rate_limited": "rate limit", "unavailable": "model not available"}
"""The endings of a session that no feature causes: the job stops, and no attempt is counted."""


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

    @property
    def checkpoint_file(self) -> Path:
        return self.state / "checkpoint.sqlite"

    def exists(self) -> bool:
        return self.features_file.is_file()

    def start(self, specs: list[TaskSpec], *, start_over: bool = False) -> None:
        features = [Feature(**step.model_dump()) for spec in specs for step in spec.steps]
        ids = [feature.id for feature in features]
        if twice := next((name for name in ids if ids.count(name) > 1), None):
            raise JobError(f'two features are named "{twice}"; run their tasks one after the other')
        if not start_over and self.exists() and self.next_open():
            raise JobError(f"{self.root} has an unfinished job; continue with --resume or replace it with --start-over")
        refuse_uncommitted_work(self.root)
        ensure_repo(self.root)
        self.state.mkdir(exist_ok=True)
        keep_rules(self.root)
        delete_checkpoint(self.checkpoint_file)  # before the new record, which it knows nothing about
        self.save(features)
        self.progress_file.write_text("# Progress\n")

    def features(self) -> list[Feature]:
        return FEATURES.validate_json(self.features_file.read_text())

    def save(self, features: list[Feature]) -> None:
        new = self.features_file.with_suffix(".new")
        new.write_text(FEATURES.dump_json(features, indent=2).decode() + "\n")
        new.replace(self.features_file)  # in one go: a job stopped while writing keeps its record

    def feature(self, feature_id: str) -> Feature:
        return next(f for f in self.features() if f.id == feature_id)

    def next_open(self) -> Feature | None:
        return next((f for f in self.features() if f.open), None)

    def mark_passed(self, feature_id: str, attempt: int) -> bool:
        """Whether this changed the record: not when the feature has passed already."""
        if self.feature(feature_id).passes:
            return False
        self._update(feature_id, passes=True, attempts=attempt, left_for_person=False, failure="")
        return True

    def mark_failed(self, feature_id: str, attempt: int, failure: str, *, left_for_person: bool) -> bool:
        """Whether this changed the record: not when the attempt is counted already."""
        if self.feature(feature_id).attempts >= attempt:
            return False
        self._update(feature_id, attempts=attempt, left_for_person=left_for_person, failure=failure)
        return True

    def _update(self, feature_id: str, **changes: Any) -> None:
        self.save([f.model_copy(update=changes) if f.id == feature_id else f for f in self.features()])

    def note(self, feature_id: str, status: str, text: str) -> None:
        stamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M")
        with self.progress_file.open("a") as fh:
            fh.write(f"\n## {stamp} · {feature_id} · {status}\n{text.strip() or '(no summary)'}\n")

    def recent_notes(self, count: int = 3) -> str:
        if not self.progress_file.is_file():
            return ""
        entries = NOTE_START.split(self.progress_file.read_text())[1:]
        return "\n\n".join(f"## {e.strip()}" for e in entries[-count:])


class JobSummary(BaseModel):
    """The whole job as its record has it, earlier runs included."""

    passed: list[str] = []
    left_for_person: dict[str, str] = {}
    """Why each of them failed the last time."""
    remaining: list[str] = []
    paused: str = ""
    """Why the job stopped early without failing (see `PAUSES`); resume it later."""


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


def research_heading(feature: TaskSpec) -> str:
    return f"# {feature.goal}\n\n"


def save_research(job: Job, feature: TaskSpec, answer: str) -> None:
    path = Workspace(job.root).resolve(f"research/{feature.id}.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{research_heading(feature)}{answer.strip()}\n")


START_AGAIN = "The unfinished changes were discarded: start again from clean code."


def handover(what: str, feedback: str, then: str = "") -> str:
    """The facts for the next session, whatever the worker says about its work."""
    facts = f"Harness: {what}."
    if feedback:
        facts += f" Last time the work was sent back because:\n{feedback[:600]}"
    return f"{facts}\n\n{then}".strip()


class JobState(TypedDict, total=False):
    """Where the job is, in small plain values. What became of the features is in the job's record, not here.

    The checkpoint file keeps it. When a key or a step changes its meaning, change `THREAD` as well.
    """

    feature: str
    """The id of the feature in progress, empty when none is open."""
    attempt: int
    resets: int
    """Handoffs in this attempt."""
    dollars: float | None
    """Spent on this feature so far, over all its attempts. None: not known."""
    status: str
    reason: str
    answer: str
    last_feedback: str
    head: str
    """The last commit when the session started, so the one in `finish` is a later one."""
    tree: str
    """The git tree with the finished work, if the job was stopped before the feature passed. Empty: not known."""


THREAD: RunnableConfig = {"configurable": {"thread_id": "job-1"}}
"""The name of the job's state in the checkpoint file. The number is the version of `JobState` and the steps: the state
of another version is not found, and the job goes on from its record."""


@dataclass
class Steps:
    """The nodes of the job's graph. The order of the steps is code; a model only works inside `work`."""

    job: Job
    config: Config
    session: Callable[..., RunResult]
    emit: Emit
    spending: Spending | None = None
    """That of the last session of this feature, if this process ran one."""

    def pick(self, state: JobState) -> JobState:
        """The first open feature. One that failed is still open, so its next attempt comes right away."""
        self.spending = None
        feature = self.job.next_open()
        if feature is None:
            return {"feature": "", "status": ""}
        dollars = state["dollars"] if state.get("feature") == feature.id else 0.0
        attempt = feature.attempts + 1
        return {"feature": feature.id, "attempt": attempt, "resets": 0, "dollars": dollars, "tree": ""}

    def work(self, state: JobState) -> JobState:
        """One fresh worker."""
        feature = self.job.feature(state["feature"])
        self.emit("feature", {"id": feature.id, "goal": feature.goal})
        context = memory_context(self.job) if self.config.harness.memory else ""
        # before the session: a stop between its end and the save of this step repeats it
        head = last_commit(self.job.root)
        self.spending = spending = Spending(self.config.prices, state["dollars"])
        session = partial(self.session, feature, extra_context=context, emit=self.emit, spending=spending)
        try:
            # an empty context, or LangGraph would make the worker's graph a part of the job's
            result = Context().run(session)
        except SandboxError:
            raise  # not the agent's fault: every feature would fail
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            self.emit("crash", {"error": error, "traceback": traceback.format_exc()})
            result = RunResult(CRASH, reason=error)
        return {
            "status": result.status,
            "reason": result.reason,
            "answer": result.answer,
            "last_feedback": result.last_feedback,
            "dollars": spending.dollars,
            "head": head,
        }

    def after_work(self, state: JobState) -> Literal["finish", "hand_off", "pause", "fail"]:
        if state["status"] == "done":
            return "finish"
        if state["status"] in PAUSES:
            return "pause"
        if state["status"] == "reset" and state["resets"] < self.config.harness.max_resets:
            return "hand_off"
        return "fail"

    def hand_off(self, state: JobState) -> JobState:
        """The next session starts from the handoff note."""
        resets, feedback = state["resets"] + 1, state["last_feedback"]
        broken = feedback.startswith(CHECKS_FAILED)
        if broken:
            discard_changes(self.job.root)  # don't hand broken code to the next session
        what = "this feature is NOT done yet; the checks have not passed"
        facts = handover(what, feedback, START_AGAIN if broken else "")
        self.job.note(
            state["feature"],
            f"handoff after a context reset ({resets}/{self.config.harness.max_resets})",
            f"{state['answer']}\n\n{facts}",
        )
        return {"resets": resets}

    def finish(self, state: JobState) -> None:
        """Marks the feature passed once its work is safe in a commit. Running it again changes nothing."""
        feature = self.job.feature(state["feature"])
        if feature.kind == "research":
            save_research(self.job, feature, state["answer"])
        commit(self.job.root, f"feat({feature.id}): {feature.goal}")
        keep_rules(self.job.root)  # finished work that is ignored, and so not in the commit, stays as well
        if self.job.mark_passed(feature.id, state["attempt"]):
            self.job.note(feature.id, "passed", state["answer"])

    def fail(self, state: JobState) -> None:
        """Counts the attempt once the workspace is clean. Running it again changes nothing."""
        discard_changes(self.job.root)
        failure = " ".join(f"{state['status']}: {state['reason']}".split())[:500]
        budget = Budget(max_dollars=self.config.harness.max_dollars, spent=lambda: state["dollars"])
        # without dollars, another attempt would end before its first call
        last = state["attempt"] >= self.config.harness.max_attempts or budget.out_of_dollars() is not None
        if self.job.mark_failed(state["feature"], state["attempt"], failure, left_for_person=last):
            failed = f"attempt {state['attempt']} of `{state['feature']}` failed"
            if last:  # the worker of the next feature reads this
                what, then = f"{failed}, and the feature is left for a person", "The unfinished changes were discarded."
            else:
                what, then = f"{failed}; this feature is NOT done yet", START_AGAIN
            facts = handover(what, state["last_feedback"], then)
            self.job.note(state["feature"], f"stopped ({failure})", f"{state['answer']}\n\n{facts}")

    def pause(self, state: JobState) -> None:
        """Not the agent's fault: no attempt is counted."""
        discard_changes(self.job.root)
        text = f"{state['reason']}\nResume the job later with --resume."
        self.job.note(state["feature"], f"paused ({PAUSES[state['status']]})", text)


def job_graph(
    steps: Steps, checkpointer: SqliteSaver | None = None
) -> CompiledStateGraph[JobState, None, JobState, JobState]:
    graph = StateGraph(JobState)
    for node in (steps.pick, steps.work, steps.hand_off, steps.finish, steps.fail, steps.pause):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "pick")
    graph.add_conditional_edges("pick", lambda state: "work" if state["feature"] else END, ["work", END])
    graph.add_conditional_edges("work", steps.after_work)
    graph.add_edge("hand_off", "work")
    graph.add_edge("finish", "pick")
    graph.add_edge("fail", "pick")
    graph.add_edge("pause", END)
    return graph.compile(checkpointer)


def has_finished_work(job: Job, state: JobState) -> bool:
    """Whether all that the last session changed is still as it left it, committed or not."""
    head, tree, now = state["head"], state["tree"], work_tree(job.root)
    work, later = changed_paths(job.root, head, tree), changed_paths(job.root, tree, now)
    if work is None or later is None:  # not known, or git has deleted the tree: any change counts as the work
        return bool(changed_paths(job.root, head, now))
    return bool(work) and work.isdisjoint(later)


def step_to_resume(job: Job, saved: StateSnapshot) -> str:
    """The saved step if the job can go on there, else nothing: then `pick` goes on from the job's record."""
    feature, state = job.next_open(), saved.values
    if not saved.tasks or feature is None:
        return ""
    if (state.get("feature"), state.get("attempt")) != (feature.id, feature.attempts + 1):
        return ""  # the step is in the record already, or the record was changed since
    task = saved.tasks[0]  # also one that has ended, if the graph did not get to the next
    ended = task.result or {}
    finished = task.name == "finish" or ended.get("status") == "done"
    if finished and feature.kind == "code" and not has_finished_work(job, cast(JobState, state | ended)):
        return ""  # someone threw the finished work away: don't pass a feature without it
    return task.name


def go_on(steps: Steps, checkpointer: SqliteSaver) -> JobState:
    """Run the job, from the step it was stopped in if there is one."""
    graph = job_graph(steps, checkpointer)
    # "sync": a step starts only once the end of the one before is saved
    run = partial(graph.invoke, config=THREAD, durability="sync")
    step = step_to_resume(steps.job, graph.get_state(THREAD))
    try:
        if step:
            state = run(None)
        if not step or step == "pause":  # the pause itself is over once its step is
            state = run({})
    except BaseException:
        saved = graph.get_state(THREAD)
        if steps.spending and saved.next == ("work",):  # what the lost session cost still counts
            graph.update_state(THREAD, {"dollars": steps.spending.dollars}, as_node="pick")
        if saved.next == ("finish",) and not saved.values["tree"]:
            with suppress(JobError):  # what stopped the job is the one to report
                graph.update_state(THREAD, {"tree": work_tree(steps.job.root)}, as_node="work")
        raise
    return cast(JobState, state)


def run_job(
    job: Job,
    config: Config,
    model: BaseChatModel,
    *,
    reviewer: BaseChatModel | None = None,
    screener: BaseChatModel | None = None,
    session: Callable[..., RunResult] = run_session,
    runner: Runner | None = None,
    emit: Emit = lambda *_: None,
    resumable: bool = True,
) -> JobSummary:
    """Work through the open features, each with a fresh worker.

    A job that was stopped goes on from its last saved step, see `go_on`. One that is not `resumable` saves none.
    A feature that keeps failing is left for a person. The reviewer and the screener use the worker's model
    unless their own is given.
    """
    if not (job.root / RULES_DIR).exists():  # a job from before they were kept
        keep_rules(job.root)
    models = {"model": model, "reviewer": reviewer, "screener": screener}
    worker = partial(session, ws=Workspace(job.root), config=config, runner=runner, **models)
    # not a stream with a mode that needs a waiter, see `PartEvents`: the steps would run where Ctrl-C can't stop them
    steps = Steps(job, config, worker, emit)
    if resumable:
        file = job.checkpoint_file
        if problem := damage(file, lambda checkpointer: job_graph(steps, checkpointer).get_state(THREAD)):
            emit("checkpoint_lost", {"reason": problem})
            delete_checkpoint(file)
        with open_checkpoint(file) as checkpointer:
            state = go_on(steps, checkpointer)
    else:
        state = cast(JobState, job_graph(steps).invoke({}))
    features = job.features()
    return JobSummary(
        passed=[f.id for f in features if f.passes],
        left_for_person={f.id: f.failure for f in features if f.left_for_person},
        remaining=[f.id for f in features if f.open],
        paused=state["reason"] if state.get("status") in PAUSES else "",
    )
