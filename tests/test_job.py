import contextlib
import functools
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest
from conftest import NestedRepo, without
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.config import get_config
from scripted import ScriptedModel, call, say, used

from harness.agent import RunResult, run_session
from harness.checkpoint import unusable
from harness.config import Config, HarnessConfig, SandboxConfig
from harness.cost import Spending
from harness.job import Feature, Job, JobState, Steps, memory_context, run_job
from harness.models import RateLimited, Unavailable
from harness.parts.check_gate import CHECKS_FAILED
from harness.parts.tools import SandboxError, ToolError
from harness.repo import (
    RULES_DIR,
    STATE_DIR,
    JobError,
    NotDiscardedError,
    changed_paths,
    commit,
    discard_changes,
    git,
    last_commit,
    workspace_diff,
)
from harness.task import TaskSpec
from harness.tools.files import Workspace
from harness.tools.shell import LocalRunner, Outcome

CONFIG = Config(
    sandbox=SandboxConfig(kind="local"),
    harness=HarnessConfig(parts=without("CheckGate", "CitationGuard", "Reviewer")),
)


FAILING_COMMIT = ("commit.cleanup", "no such mode")
"""A git setting that only `git commit` refuses."""


def spec(id: str) -> TaskSpec:
    return TaskSpec(id=id, goal=f"Create the file {id}.py", acceptance=["the file exists"])


@pytest.fixture
def job(tmp_path: Path) -> Job:
    (tmp_path / "README.md").write_text("practice\n")
    job = Job(tmp_path)
    job.start([spec("one"), spec("two")])
    return job


@pytest.mark.parametrize("rules", ["", ".harness/\n"])
def test_a_job_starts_where_a_sandbox_command_ran_before(tmp_path: Path, rules: str) -> None:
    (tmp_path / ".harness").mkdir()  # the sandbox makes it, to mount it read-only
    (tmp_path / "kept.py").write_text("x = 1\n")
    if rules:
        (tmp_path / ".gitignore").write_text(rules)
    Job(tmp_path).start([spec("one")])
    files = git(tmp_path, "ls-files").stdout.split()
    assert files == ([".gitignore"] if rules else []) + ["kept.py"]


def test_tasks_with_a_feature_of_the_same_name_do_not_start_together(tmp_path: Path) -> None:
    jobs = [TaskSpec(id=name, goal="Write two files", acceptance=["ok"], features=[spec("one")]) for name in "ab"]
    with pytest.raises(JobError, match='two features are named "one"'):
        Job(tmp_path).start(jobs)
    assert list(tmp_path.iterdir()) == []


def log(job: Job) -> list[str]:
    return git(job.root, "log", "--format=%s").stdout.split("\n")[:-1]


def test_features_pass_get_committed_and_noted(job: Job) -> None:
    model = ScriptedModel(
        [
            call("write_file", path="one.py", content="x = 1\n"),
            say("created one.py"),
            call("write_file", path="two.py", content="y = 2\n"),
            say("created two.py"),
        ]
    )
    summary = run_job(job, CONFIG, model, runner=LocalRunner())
    assert summary.passed == ["one", "two"] and not summary.left_for_person
    assert [f.passes for f in job.features()] == [True, True]
    assert log(job) == [
        "feat(two): Create the file two.py",
        "feat(one): Create the file one.py",
        "chore: starting point for the harness",
    ]
    assert "one · passed\ncreated one.py" in job.progress_file.read_text()
    assert ".harness" not in git(job.root, "ls-files").stdout


def test_second_session_sees_notes_and_commits(job: Job) -> None:
    model = ScriptedModel([call("write_file", path="one.py", content="x = 1\n"), say("did one"), say("did two")])
    run_job(job, CONFIG, model, runner=LocalRunner())
    second_task = model.calls[2][1]["content"]
    assert "Notes from earlier sessions" in second_task and "did one" in second_task
    assert "feat(one): Create the file one.py" in second_task


def test_memory_can_be_switched_off(job: Job) -> None:
    config = CONFIG.model_copy(update={"harness": CONFIG.harness.model_copy(update={"memory": False})})
    model = ScriptedModel([say("did one"), say("did two")])
    run_job(job, config, model, runner=LocalRunner())
    assert "Notes from earlier sessions" not in model.calls[1][1]["content"]


class Workers:
    """Sessions on a script. Each one leaves a file behind and notes what it found in the workspace."""

    def __init__(self, job: Job, *results: RunResult | BaseException) -> None:
        self.job = job
        self.results = iter(results)
        self.features: list[str] = []
        self.clean: list[bool] = []
        self.contexts: list[str] = []

    def __call__(self, feature: TaskSpec, *args: Any, **kwargs: Any) -> RunResult:
        self.features.append(feature.id)
        self.contexts.append(kwargs["extra_context"])
        self.clean.append(git(self.job.root, "status", "--short").stdout == "")
        (self.job.root / f"{feature.id}-{len(self.features)}.py").write_text("x = 1\n")
        result = next(self.results)
        if isinstance(result, BaseException):
            raise result
        return result


DONE = RunResult("done", "Did it.")
FAILED = RunResult("max_steps", "All of it is done and passed!", reason="step limit")


def attempts(config: Config, count: int) -> Config:
    return config.model_copy(update={"harness": config.harness.model_copy(update={"max_attempts": count})})


@pytest.mark.parametrize("failure", [FAILED, RuntimeError("model went away")], ids=["fails", "raises"])
def test_a_failed_feature_passes_on_its_second_attempt(job: Job, failure: Any) -> None:
    workers = Workers(job, failure, DONE, DONE)
    summary = run_job(job, CONFIG, ScriptedModel([]), session=workers)
    assert summary.passed == ["one", "two"] and not summary.left_for_person
    assert workers.features == ["one", "one", "two"] and workers.clean == [True] * 3
    assert [(f.attempts, f.failure) for f in job.features()] == [(2, ""), (1, "")]
    assert git(job.root, "ls-files").stdout.split() == ["README.md", "one-2.py", "two-3.py"]
    assert ("step limit" if failure is FAILED else "model went away") in workers.contexts[1]


def test_a_feature_that_fails_twice_is_left_for_a_person_and_the_next_one_runs(job: Job) -> None:
    workers = Workers(job, FAILED, RuntimeError("model\nwent away"), DONE)
    summary = run_job(job, CONFIG, ScriptedModel([]), session=workers)
    assert summary.left_for_person == {"one": "crash: RuntimeError: model went away"}
    assert summary.passed == ["two"] and summary.remaining == []
    assert workers.features == ["one", "one", "two"] and workers.clean == [True] * 3
    assert git(job.root, "ls-files").stdout.split() == ["README.md", "two-3.py"]

    again = Workers(job)  # a resumed job does not take it back from the person
    assert run_job(job, CONFIG, ScriptedModel([]), session=again) == summary and not again.features


def test_the_outcome_comes_from_the_record_and_not_from_the_worker(job: Job) -> None:
    job.save([*job.features(), Feature(**spec("three").model_dump())])
    run_job(job, attempts(CONFIG, 1), ScriptedModel([]), session=Workers(job, FAILED, DONE, RunResult("rate_limited")))
    assert [f.outcome for f in job.features()] == [
        "one: left for a person after 1 attempt (max_steps: step limit)",
        "two: passed after 1 attempt",
        "three: open",
    ]


def test_every_session_is_a_fresh_worker_outside_the_graph_of_the_job(job: Job) -> None:
    def session(*args: Any, **kwargs: Any) -> RunResult:
        with pytest.raises(RuntimeError, match="outside of a runnable context"):
            get_config()  # in the graph of the job, its checkpoints would keep the worker's messages
        return DONE

    model = ScriptedModel([say("did one"), say("did two")])
    run_job(job, CONFIG, model)
    assert [len(sent) for sent in model.calls] == [2, 2]  # the system prompt and the task

    job.start([spec("three")])
    assert run_job(job, CONFIG, model, session=session).passed == ["three"]


def test_a_crash_is_in_the_trace(job: Job) -> None:
    events: list[tuple[str, Any]] = []
    workers = Workers(job, RuntimeError("model went away"), DONE, DONE)
    run_job(job, CONFIG, ScriptedModel([]), session=workers, emit=lambda name, data: events.append((name, data)))
    assert [name for name, _ in events] == ["feature", "crash", "feature", "feature"]
    assert events[1][1]["error"] == "RuntimeError: model went away"
    assert "in __call__" in events[1][1]["traceback"]


def test_a_failed_feature_keeps_its_attempts_when_the_job_is_paused_and_resumed(job: Job) -> None:
    limited = RunResult("rate_limited", reason="daily cap")
    summary = run_job(job, CONFIG, ScriptedModel([]), session=Workers(job, FAILED, limited))
    assert summary.paused == "daily cap" and summary.remaining == ["one", "two"]
    assert job.features()[0].attempts == 1
    summary = run_job(job, CONFIG, ScriptedModel([]), session=Workers(job, FAILED, DONE))
    assert list(summary.left_for_person) == ["one"] and summary.passed == ["two"]


def test_an_unbuildable_sandbox_stops_the_job_without_counting_an_attempt(job: Job) -> None:
    class Broken(LocalRunner):
        def run(self, argv: list[str], cwd: Path, timeout: float) -> Outcome:
            raise SandboxError("no sandbox")

    # a worker that keeps trying would use up its steps, and that counts
    write, retry = call("write_file", path="one.py", content="x = 1\n"), call("run_command", command="ls")
    model = ScriptedModel([write, *[retry] * 90])
    with pytest.raises(SandboxError, match="no sandbox"):
        run_job(job, CONFIG, model, runner=Broken())
    assert job.features()[0].attempts == 0 and (job.root / "one.py").exists()


def test_an_unavailable_model_stops_the_job_without_counting_an_attempt(job: Job) -> None:
    refused = Unavailable("HTTP 401: bad key; check the API key")
    summary = run_job(job, CONFIG, ScriptedModel([refused] * 4), runner=LocalRunner())
    assert summary.paused == "HTTP 401: bad key; check the API key" and summary.remaining == ["one", "two"]
    assert job.features()[0].attempts == 0 and not summary.left_for_person
    assert "one · paused (model not available)" in job.progress_file.read_text()

    assert run_job(job, CONFIG, ScriptedModel([say("one"), say("two")]), runner=LocalRunner()).passed == ["one", "two"]


def test_an_unavailable_reviewer_stops_the_job_without_counting_an_attempt(job: Job) -> None:
    worker = ScriptedModel([call("write_file", path="one.py", content="x = 1\n"), say("done")])
    reviewer = ScriptedModel([Unavailable("cannot reach the server")])
    summary = run_job(job, REVIEWED, worker, reviewer=reviewer, runner=LocalRunner())
    assert summary.paused == "cannot reach the server" and job.features()[0].attempts == 0


@pytest.mark.parametrize("memory_of", ["fail", "hand_off"])
def test_the_next_session_reads_why_the_last_one_failed(job: Job, memory_of: str) -> None:
    feedback = f"{CHECKS_FAILED}\n\n## ruff failed\nF821\n\n## mypy failed\none.py:1\n\n## pytest failed\nassert 2 == 3"
    status: Any = "max_steps" if memory_of == "fail" else "reset"
    first = RunResult(status, "All done!", reason="step limit of 3 reached", last_feedback=feedback)
    workers = Workers(job, first, DONE, DONE)
    run_job(job, CONFIG, ScriptedModel([]), session=workers)
    context = workers.contexts[1]
    assert "this feature is NOT done yet" in context and "assert 2 == 3" in context and "were discarded" in context
    assert ("step limit of 3 reached" in context) == (memory_of == "fail")
    assert ("attempt 1 of `one` failed" in context) == (memory_of == "fail")
    assert "assert 2 == 3\n\nThe unfinished changes were discarded: start again from clean code." in context


def test_the_next_feature_is_not_told_to_go_on_with_one_that_is_left_for_a_person(job: Job) -> None:
    sent_back = RunResult("max_steps", "All done!", reason="step limit", last_feedback=f"{CHECKS_FAILED}\n\nF821")
    workers = Workers(job, sent_back, sent_back, DONE)
    run_job(job, CONFIG, ScriptedModel([]), session=workers)
    last_note = workers.contexts[2].split("\n## ")[2]
    assert "attempt 2 of `one` failed, and the feature is left for a person" in last_note
    assert "F821\n\nThe unfinished changes were discarded." in last_note
    assert "NOT done yet" not in last_note and "start again" not in last_note


@pytest.mark.parametrize("spent", [1.0, None], ids=["used up", "unknown"])
def test_a_crash_without_dollars_left_keeps_its_reason_and_gets_no_second_attempt(
    job: Job, spent: float | None
) -> None:
    def session(feature: TaskSpec, *args: Any, spending: Spending, **kwargs: Any) -> RunResult:
        if feature.id == "two":
            return DONE
        spending.dollars = spent
        raise RuntimeError("a bug")

    config = CONFIG.model_copy(update={"harness": CONFIG.harness.model_copy(update={"max_dollars": 1.0})})
    summary = run_job(job, config, ScriptedModel([]), session=session)
    assert summary.left_for_person == {"one": "crash: RuntimeError: a bug"} and summary.passed == ["two"]
    assert job.features()[0].attempts == 1


def test_a_job_from_before_attempts_were_limited_resumes(job: Job) -> None:
    old = [f.model_dump(exclude={"left_for_person", "failure"}) for f in job.features()]
    old[0]["attempts"] = 1
    job.features_file.write_text(json.dumps(old))
    assert run_job(job, CONFIG, ScriptedModel([]), session=Workers(job, DONE, DONE)).passed == ["one", "two"]


class CtrlC(LocalRunner):
    """Ctrl-C while a command of the agent runs."""

    def __init__(self) -> None:
        self.log: list[str] = []

    def run(self, argv: list[str], cwd: Path, timeout: float) -> Outcome:
        self.log.append("starts")
        signal.raise_signal(signal.SIGINT)
        self.log.append("ends")
        return super().run(argv, cwd, timeout)


def test_ctrl_c_stops_the_job_at_once_and_counts_no_attempt(job: Job) -> None:
    write = call("write_file", path="one.py", content="x = 1\n")
    model, runner = ScriptedModel([write, call("run_command", command="ls"), say("never asked")]), CtrlC()
    with pytest.raises(KeyboardInterrupt):
        run_job(job, CONFIG, model, runner=runner)
    assert runner.log == ["starts"] and len(model.calls) == 2
    assert job.features()[0].attempts == 0 and (job.root / "one.py").exists()

    resumed = ScriptedModel([say("one"), say("two")])
    assert run_job(job, CONFIG, resumed, runner=LocalRunner()).passed == ["one", "two"]
    assert "Uncommitted work in progress" in resumed.calls[0][1]["content"]
    assert [f.attempts for f in job.features()] == [1, 1]
    assert "one.py" in git(job.root, "ls-files").stdout


RESET = RunResult("reset", "Half of it.")


def stop_at(monkeypatch: pytest.MonkeyPatch, step: str, visit: int, *, ends: bool) -> None:
    """Ctrl-C at the start or the end of a step, the given time the job gets there."""
    real, visits = getattr(Steps, step), iter(range(100))

    @functools.wraps(real)
    def stopped(self: Steps, state: JobState) -> Any:
        stop = next(visits) == visit
        if stop and not ends:
            raise KeyboardInterrupt
        update = real(self, state)
        if stop:
            raise KeyboardInterrupt
        return update

    monkeypatch.setattr(Steps, step, stopped)


@pytest.mark.parametrize("ends", [False, True], ids=["starts", "ends"])
@pytest.mark.parametrize(
    ("step", "visit"), [*[("pick", n) for n in range(4)], ("hand_off", 0), ("fail", 0), ("finish", 0), ("finish", 1)]
)
def test_a_job_stopped_between_sessions_repeats_none(
    job: Job, monkeypatch: pytest.MonkeyPatch, step: str, visit: int, ends: bool
) -> None:
    workers = Workers(job, RESET, FAILED, DONE, DONE)
    stop_at(monkeypatch, step, visit, ends=ends)
    with pytest.raises(KeyboardInterrupt):
        run_job(job, CONFIG, ScriptedModel([]), session=workers)
    assert run_job(job, CONFIG, ScriptedModel([]), session=workers).passed == ["one", "two"]
    assert workers.features == ["one", "one", "one", "two"] and workers.clean == [True, False, True, True]
    assert [f.attempts for f in job.features()] == [2, 1] and len(log(job)) == 3
    assert git(job.root, "ls-files").stdout.split() == ["README.md", "one-3.py", "two-4.py"]


def test_a_job_stopped_mid_feature_resumes_from_its_last_saved_step_with_the_same_attempt(job: Job) -> None:
    config = CONFIG.model_copy(update={"harness": CONFIG.harness.model_copy(update={"max_resets": 1})})
    with pytest.raises(KeyboardInterrupt):
        run_job(job, config, ScriptedModel([]), session=Workers(job, FAILED, RESET, KeyboardInterrupt()))
    assert job.features()[0].attempts == 1

    # still the second attempt, with its only handoff used up
    summary = run_job(job, config, ScriptedModel([]), session=Workers(job, RESET, DONE))
    assert list(summary.left_for_person) == ["one"] and summary.passed == ["two"]
    assert job.features()[0].attempts == 2


KILLED = """
import os, sys
from pathlib import Path
from langchain_core.language_models import FakeListChatModel
import harness.job
from harness.agent import RunResult
from harness.config import Config

job = harness.job.Job(Path(sys.argv[1]))

def session(*args, **kwargs):
    (job.root / "one.py").write_text("x = 1")
    return RunResult("done", "Did it.")

harness.job.Job.mark_passed = lambda *args: os._exit(9)
harness.job.run_job(job, Config(), FakeListChatModel(responses=[]), session=session)
"""


def test_a_job_that_was_killed_after_the_commit_marks_the_feature_passed(job: Job) -> None:
    assert subprocess.run([sys.executable, "-c", KILLED, str(job.root)]).returncode == 9
    assert len(log(job)) == 2 and not job.features()[0].passes
    workers = Workers(job, DONE)
    assert run_job(job, CONFIG, ScriptedModel([]), session=workers).passed == ["one", "two"]
    assert workers.features == ["two"] and len(log(job)) == 3


def test_a_reviewed_feature_that_is_committed_is_not_reviewed_again(job: Job, monkeypatch: pytest.MonkeyPatch) -> None:
    def stopped(*args: Any) -> bool:
        raise KeyboardInterrupt

    worker = ScriptedModel([call("write_file", path="one.py", content="x = 1\n"), say("did one"), say("did two")])
    reviewer = ScriptedModel([say('{"verdict": "approve"}')] * 2)
    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(Job, "mark_passed", stopped)
        run_job(job, REVIEWED, worker, reviewer=reviewer, runner=LocalRunner())
    assert len(log(job)) == 2 and not job.features()[0].passes and len(reviewer.calls) == 1

    run_job(job, REVIEWED, worker, reviewer=reviewer, runner=LocalRunner())
    assert next((f.passes, f.attempts) for f in job.features()) == (True, 1)
    assert "one · passed\ndid one" in job.progress_file.read_text()
    assert "Create the file two.py" in worker.calls[2][1]["content"]


def test_finished_work_whose_commit_failed_is_committed_on_resume(job: Job) -> None:
    git(job.root, "config", *FAILING_COMMIT)
    workers = Workers(job, DONE, DONE)
    with pytest.raises(JobError, match="not committed"):
        run_job(job, CONFIG, ScriptedModel([]), session=workers)
    git(job.root, "config", "commit.cleanup", "strip")
    assert run_job(job, CONFIG, ScriptedModel([]), session=workers).passed == ["one", "two"]
    assert workers.features == ["one", "two"] and "one-1.py" in git(job.root, "ls-files").stdout


def test_the_commits_of_the_harness_are_not_signed(job: Job) -> None:
    for key, value in {"commit.gpgsign": "true", "gpg.format": "openpgp", "gpg.program": "false"}.items():
        git(job.root, "config", key, value)
    assert run_job(job, CONFIG, ScriptedModel([]), session=Workers(job, DONE, DONE)).passed == ["one", "two"]


def test_a_feature_whose_finished_work_was_thrown_away_does_not_pass_without_it(
    job: Job, monkeypatch: pytest.MonkeyPatch
) -> None:
    workers = Workers(job, DONE, DONE, DONE)
    stop_at(monkeypatch, "finish", 0, ends=False)
    with pytest.raises(KeyboardInterrupt):
        run_job(job, CONFIG, ScriptedModel([]), session=workers)
    discard_changes(job.root)
    run_job(job, CONFIG, ScriptedModel([]), session=workers)
    assert workers.features == ["one", "one", "two"] and [f.attempts for f in job.features()] == [1, 1]


@pytest.mark.parametrize("committed", [True, False], ids=["committed", "uncommitted"])
def test_other_work_does_not_count_as_the_finished_work_that_was_thrown_away(
    job: Job, monkeypatch: pytest.MonkeyPatch, committed: bool
) -> None:
    workers = Workers(job, DONE, DONE, DONE)
    stop_at(monkeypatch, "finish", 0, ends=False)
    with pytest.raises(KeyboardInterrupt):
        run_job(job, CONFIG, ScriptedModel([]), session=workers)
    discard_changes(job.root)
    (job.root / "mine.txt").write_text("something else\n")
    if committed:
        commit(job.root, "docs: something else")
    run_job(job, CONFIG, ScriptedModel([]), session=workers)
    assert workers.features == ["one", "one", "two"] and [f.attempts for f in job.features()] == [1, 1]


def test_a_commit_by_a_person_does_not_hide_the_one_of_the_harness(job: Job, monkeypatch: pytest.MonkeyPatch) -> None:
    def stopped(*args: Any) -> bool:
        raise KeyboardInterrupt

    workers = Workers(job, DONE, DONE)
    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(Job, "mark_passed", stopped)
        run_job(job, CONFIG, ScriptedModel([]), session=workers)
    (job.root / "mine.txt").write_text("something else\n")
    commit(job.root, "docs: something else")
    run_job(job, CONFIG, ScriptedModel([]), session=workers)
    assert workers.features == ["one", "two"]


@pytest.mark.parametrize("change", ["edited", "deleted", "staged"])
def test_finished_work_passes_only_as_the_session_left_it(
    job: Job, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    def session(*args: Any, **kwargs: Any) -> RunResult:
        (job.root / "README.md").write_text("finished\n")
        (job.root / "link").symlink_to("nowhere")
        return workers(*args, **kwargs)

    workers = Workers(job, DONE)
    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        stop_at(patch, "finish", 0, ends=False)
        run_job(job, CONFIG, ScriptedModel([]), session=session)
    if change == "edited":
        (job.root / "one-1.py").write_text("x = 2\n")
    elif change == "deleted":
        (job.root / "one-1.py").unlink()
    else:
        git(job.root, "add", ".")
    again = Workers(job, DONE, DONE)
    assert run_job(job, CONFIG, ScriptedModel([]), session=again).passed == ["one", "two"]
    assert again.features == (["two"] if change == "staged" else ["one", "two"])


def stop_before_the_commit(job: Job, change: Callable[[Path], object]) -> None:
    """Ctrl-C once the session for `one` has made its change and is done."""

    def session(*args: Any, **kwargs: Any) -> RunResult:
        change(job.root)
        return DONE

    with pytest.MonkeyPatch.context() as patch, pytest.raises(KeyboardInterrupt):
        stop_at(patch, "finish", 0, ends=False)
        run_job(job, CONFIG, ScriptedModel([]), session=session)


def sessions_on_resume(job: Job) -> list[str]:
    """Only `two` if the finished work for `one` counts."""
    workers = Workers(job, DONE, DONE)
    assert run_job(job, CONFIG, ScriptedModel([]), session=workers).passed == ["one", "two"]
    return workers.features


def write_one(root: Path) -> None:
    (root / "one.py").write_text("x = 1\n")


def rename(root: Path) -> None:
    (root / "README.md").rename(root / "GUIDE.md")


def nothing(root: Path) -> None:
    pass


def add_mine(root: Path) -> None:
    (root / "mine.txt").write_text("something else\n")


def commit_all(root: Path) -> None:
    git(root, "add", "-A")
    git(root, "commit", "-qm", "by hand")


@pytest.mark.parametrize(
    ("work", "later"),
    [
        (write_one, add_mine),
        (write_one, commit_all),
        (rename, lambda root: git(root, "add", "-A")),
        (rename, lambda root: git(root, "reset", "-q")),
        (rename, add_mine),
    ],
    ids=["new file", "committed by hand", "staged rename", "unstaged rename", "new file beside a rename"],
)
def test_finished_work_passes_whatever_else_happened(
    job: Job, work: Callable[[Path], object], later: Callable[[Path], object]
) -> None:
    stop_before_the_commit(job, work)
    later(job.root)
    assert sessions_on_resume(job) == ["two"]
    files = git(job.root, "ls-tree", "--name-only", "HEAD~").stdout.split()
    assert ("one.py" if work is write_one else "GUIDE.md") in files
    assert work is write_one or "README.md" not in files


def test_finished_work_is_not_lost_to_a_new_file_when_the_dollars_are_used_up(job: Job) -> None:
    def session(*args: Any, spending: Spending, **kwargs: Any) -> RunResult:
        if spending.dollars:
            return FAILED
        write_one(job.root)
        spending.dollars = 1.0
        return DONE

    config = CONFIG.model_copy(update={"harness": CONFIG.harness.model_copy(update={"max_dollars": 1.0})})
    git(job.root, "config", *FAILING_COMMIT)
    with pytest.raises(JobError, match="not committed"):
        run_job(job, config, ScriptedModel([]), session=session)
    git(job.root, "config", "commit.cleanup", "strip")
    (job.root / ".DS_Store").write_text("")
    assert "one" in run_job(job, config, ScriptedModel([]), session=session).passed
    assert (job.root / "one.py").exists()


def rename_and_stage(root: Path) -> None:
    rename(root)
    git(root, "add", "-A")


def empty(root: Path) -> None:
    (root / "README.md").write_text("")


@pytest.mark.parametrize(
    ("work", "later"),
    [
        (rename_and_stage, lambda root: git(root, "checkout", "-q", "HEAD", "--", "README.md")),
        (empty, lambda root: (root / "README.md").unlink()),
        (write_one, lambda root: (root / "one.py").chmod(0o755)),
        (
            lambda root: add_repo(root / "sub"),
            lambda root: git(root / "sub", "commit", "-q", "--allow-empty", "-m", "second"),
        ),
        (nothing, nothing),
        (nothing, add_mine),
    ],
    ids=["old name is back", "emptied, then deleted", "mode", "nested commit", "no changes", "no changes, new file"],
)
def test_a_feature_gets_a_new_session_without_the_work_as_it_was(
    job: Job, work: Callable[[Path], object], later: Callable[[Path], object]
) -> None:
    stop_before_the_commit(job, work)
    later(job.root)
    assert sessions_on_resume(job) == ["one", "two"]


def test_what_a_person_adds_between_two_stops_is_not_the_work(job: Job) -> None:
    stop_before_the_commit(job, write_one)
    add_mine(job.root)
    stop_before_the_commit(job, nothing)
    (job.root / "mine.txt").unlink()
    assert sessions_on_resume(job) == ["two"]


def test_each_feature_has_its_own_finished_work(job: Job, monkeypatch: pytest.MonkeyPatch) -> None:
    def session(feature: TaskSpec, *args: Any, **kwargs: Any) -> RunResult:
        (job.root / f"{feature.id}.py").write_text("x = 1\n")
        return DONE

    stop_before_the_commit(job, write_one)
    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        stop_at(patch, "finish", 1, ends=False)
        run_job(job, CONFIG, ScriptedModel([]), session=session)
    assert run_job(job, CONFIG, ScriptedModel([]), session=Workers(job)).passed == ["one", "two"]


@pytest.mark.parametrize("planted", [0, 1])
def test_a_saved_commit_is_never_read_as_an_option(job: Job, tmp_path: Path, planted: int) -> None:
    file = tmp_path / "mine.txt"
    file.write_text("mine")
    names = ["HEAD", "HEAD"]
    names[planted] = f"--output={file}"
    assert changed_paths(job.root, *names) is None
    assert file.read_text() == "mine"


@pytest.mark.parametrize("thrown_away", [False, True])
def test_any_change_counts_as_the_work_once_git_has_deleted_the_tree_of_it(job: Job, thrown_away: bool) -> None:
    stop_before_the_commit(job, write_one)
    tree = git(job.root, "write-tree").stdout.strip()
    git(job.root, "reset", "-q")
    git(job.root, "prune", "--expire=now")
    assert git(job.root, "cat-file", "-e", tree).returncode != 0
    if thrown_away:
        discard_changes(job.root)
    else:
        add_mine(job.root)  # or the harness would write the same tree again
    assert sessions_on_resume(job) == (["one", "two"] if thrown_away else ["two"])


def test_any_change_counts_as_the_work_when_git_could_not_add_it(job: Job) -> None:
    def work(root: Path) -> None:
        write_one(root)
        git(root, "init", "-q", "nested")

    stop_before_the_commit(job, work)
    shutil.rmtree(job.root / "nested")
    assert sessions_on_resume(job) == ["two"]


@pytest.mark.parametrize("tracked", [False, True])
def test_a_stop_stages_the_finished_work_but_never_the_job_state(job: Job, tracked: bool) -> None:
    if tracked:
        git(job.root, "add", "--force", STATE_DIR)
        git(job.root, "commit", "-qm", "state in git")
    before = git(job.root, "ls-files", "--stage", STATE_DIR).stdout

    def work(root: Path) -> None:
        write_one(root)
        (root / ".gitignore").write_text("!.harness/\n")
        job.note("one", "changed", "the job state")

    stop_before_the_commit(job, work)
    assert git(job.root, "diff", "--cached", "--name-only").stdout.split() == [".gitignore", "one.py"]
    assert git(job.root, "ls-files", "--stage", STATE_DIR).stdout == before
    assert len(log(job)) == (2 if tracked else 1)


@pytest.mark.parametrize("status", ["max_steps", "rate_limited", "reset"])
def test_a_job_stopped_while_it_discards_goes_on_with_that(job: Job, status: Any) -> None:
    lock = job.root / ".git" / "index.lock"

    def session(*args: Any, **kwargs: Any) -> RunResult:
        (job.root / "failed.py").write_text("x = 1\n")
        lock.touch()
        return RunResult(status, reason="a reason", last_feedback=CHECKS_FAILED)

    for _ in range(2):  # what is in the way is still there the first time it resumes
        with pytest.raises(NotDiscardedError):
            run_job(job, CONFIG, ScriptedModel([]), session=session)
    lock.unlink()
    workers = Workers(job, DONE, DONE)
    summary = run_job(job, CONFIG, ScriptedModel([]), session=workers)
    assert summary.passed == ["one", "two"] and not summary.paused and workers.clean == [True, True]
    assert job.features()[0].attempts == (2 if status == "max_steps" else 1)
    assert "failed.py" not in git(job.root, "ls-files").stdout


@pytest.mark.parametrize("end", [KeyboardInterrupt(), SandboxError("no sandbox"), RunResult("rate_limited")])
def test_the_dollars_spent_on_a_feature_survive_a_stop(job: Job, end: Any) -> None:
    found: list[float | None] = []

    def session(*args: Any, spending: Spending, **kwargs: Any) -> RunResult:
        found.append(spending.dollars)
        assert spending.dollars is not None
        spending.dollars += 0.25
        result: RunResult | BaseException = {1: FAILED, 2: end, 3: end}.get(len(found), DONE)
        if isinstance(result, BaseException):
            raise result
        return result

    for _ in range(2):
        with contextlib.suppress(KeyboardInterrupt, SandboxError):
            run_job(job, CONFIG, ScriptedModel([]), session=session)
    assert run_job(job, CONFIG, ScriptedModel([]), session=session).passed == ["one", "two"]
    assert found == [0, 0.25, 0.5, 0.75, 0]  # the next feature has its own


def test_a_feature_does_not_get_the_dollars_of_the_one_before(job: Job, monkeypatch: pytest.MonkeyPatch) -> None:
    found: list[float | None] = []

    def session(*args: Any, spending: Spending, **kwargs: Any) -> RunResult:
        found.append(spending.dollars)
        spending.dollars = 0.25
        return DONE

    stop_at(monkeypatch, "work", 1, ends=False)
    with pytest.raises(KeyboardInterrupt):
        run_job(job, CONFIG, ScriptedModel([]), session=session)
    run_job(job, CONFIG, ScriptedModel([]), session=session)
    assert found == [0, 0]


def test_the_record_decides_where_it_and_the_checkpoint_disagree(job: Job, monkeypatch: pytest.MonkeyPatch) -> None:
    stop_at(monkeypatch, "finish", 0, ends=False)
    with pytest.raises(KeyboardInterrupt):
        run_job(job, CONFIG, ScriptedModel([]), session=Workers(job, DONE))
    job.mark_failed("one", 2, "left by hand", left_for_person=True)
    workers = Workers(job, DONE)
    summary = run_job(job, CONFIG, ScriptedModel([]), session=workers)
    assert summary.left_for_person == {"one": "left by hand"} and workers.features == ["two"]


def no_database(file: Path) -> None:
    file.write_text("not a database, but long enough to be taken for one" * 100)


def broken_pages(file: Path) -> None:
    data = file.read_bytes()
    file.write_bytes(data[:4096] + b"\xff" * (len(data) - 4096))


def one_broken_page(file: Path) -> None:
    """In a table that is only read in part to find the saved step."""
    with contextlib.closing(sqlite3.connect(file)) as connection:
        found = connection.execute("SELECT rootpage FROM sqlite_master WHERE name = 'writes'")
        start = (found.fetchone()[0] - 1) * 4096
    data = file.read_bytes()
    file.write_bytes(data[:start] + b"\xff" * 4096 + data[start + 4096 :])


def cut_off(file: Path) -> None:
    file.write_bytes(file.read_bytes()[:5000])


def execute(file: Path, sql: str) -> None:
    with contextlib.closing(sqlite3.connect(file)) as connection:
        connection.executescript(sql)


def other_tables(file: Path) -> None:
    execute(file, "DROP TABLE checkpoints; CREATE TABLE checkpoints (thread_id TEXT)")


def unreadable_values(file: Path) -> None:
    execute(file, "UPDATE checkpoints SET checkpoint = x'c1ff'")


def other_version(file: Path) -> None:
    execute(file, "UPDATE checkpoints SET thread_id = 'job-0'")


@pytest.mark.parametrize(
    "spoil",
    [
        Path.unlink,
        no_database,
        broken_pages,
        one_broken_page,
        cut_off,
        other_tables,
        unreadable_values,
        other_version,
    ],
)
def test_a_job_without_a_usable_checkpoint_goes_on_from_its_record(job: Job, spoil: Callable[[Path], None]) -> None:
    with pytest.raises(KeyboardInterrupt):
        run_job(job, CONFIG, ScriptedModel([]), session=Workers(job, FAILED, KeyboardInterrupt()))
    spoil(job.checkpoint_file)
    events: list[str] = []
    workers = Workers(job, DONE, DONE)
    emit = lambda name, _: events.append(name)  # noqa: E731
    assert run_job(job, CONFIG, ScriptedModel([]), session=workers, emit=emit).passed == ["one", "two"]
    assert [f.attempts for f in job.features()] == [2, 1] and workers.clean == [False, True]
    assert ("checkpoint_lost" in events) == (spoil not in (Path.unlink, other_version))


@dataclass
class Planted:
    loaded: ClassVar[int] = 0

    def __post_init__(self) -> None:
        Planted.loaded += 1


def test_the_checkpoint_never_makes_the_harness_load_a_class(job: Job) -> None:
    with pytest.raises(KeyboardInterrupt):
        run_job(job, CONFIG, ScriptedModel([]), session=Workers(job, KeyboardInterrupt()))
    _, value = JsonPlusSerializer().dumps_typed({"answer": Planted()})
    with contextlib.closing(sqlite3.connect(job.checkpoint_file)) as connection, connection:
        connection.execute("UPDATE checkpoints SET checkpoint = ?", (value,))
    before = Planted.loaded
    run_job(job, CONFIG, ScriptedModel([]), session=Workers(job, DONE, DONE))
    assert Planted.loaded == before


def test_the_advice_for_an_unusable_checkpoint_names_every_file_of_it(job: Job) -> None:
    message = str(unusable(job.checkpoint_file, sqlite3.OperationalError("attempt to write a readonly database")))
    assert all(name in message for name in ("checkpoint.sqlite", "checkpoint.sqlite-wal", "checkpoint.sqlite-shm"))


def test_a_checkpoint_in_use_is_kept_and_stops_the_job(job: Job, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(KeyboardInterrupt):
        run_job(job, CONFIG, ScriptedModel([]), session=Workers(job, KeyboardInterrupt()))
    connect = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda file, **options: connect(file, timeout=0, **options))
    with contextlib.closing(connect(job.checkpoint_file, isolation_level=None)) as other:
        other.execute("PRAGMA locking_mode=EXCLUSIVE")
        other.execute("BEGIN EXCLUSIVE")
        with pytest.raises(JobError, match=r"checkpoint\.sqlite cannot be used: database is locked"):
            run_job(job, CONFIG, ScriptedModel([]), session=Workers(job))
    assert run_job(job, CONFIG, ScriptedModel([]), session=Workers(job, DONE, DONE)).passed == ["one", "two"]


@pytest.mark.parametrize("thrown_away", [False, True])
def test_a_finished_session_is_only_repeated_without_its_work_when_the_step_after_it_was_not_saved(
    job: Job, monkeypatch: pytest.MonkeyPatch, thrown_away: bool
) -> None:
    put, workers = SqliteSaver.put, Workers(job, DONE, DONE, DONE)

    def full(*args: Any) -> Any:
        if workers.features:
            raise sqlite3.OperationalError("database or disk is full")
        return put(*args)

    with monkeypatch.context() as patch, pytest.raises(JobError, match="cannot be used: database or disk is full"):
        patch.setattr(SqliteSaver, "put", full)
        run_job(job, CONFIG, ScriptedModel([]), session=workers)
    if thrown_away:
        discard_changes(job.root)
    assert run_job(job, CONFIG, ScriptedModel([]), session=workers).passed == ["one", "two"]
    assert workers.features == (["one", "one", "two"] if thrown_away else ["one", "two"])


def test_a_stop_right_after_a_session_repeats_none(job: Job, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_git(*args: Any) -> str:
        assert not workers.features, "nothing may run between the end of a session and its save"
        return last_commit(*args)

    workers = Workers(job, DONE)
    stop_at(monkeypatch, "finish", 0, ends=False)
    monkeypatch.setattr("harness.job.last_commit", no_git)
    with pytest.raises(KeyboardInterrupt):
        run_job(job, CONFIG, ScriptedModel([]), session=workers)


def test_a_new_job_starts_with_a_clean_checkpoint(job: Job, monkeypatch: pytest.MonkeyPatch) -> None:
    stop_at(monkeypatch, "finish", 0, ends=False)
    with pytest.raises(KeyboardInterrupt):
        run_job(job, CONFIG, ScriptedModel([]), session=Workers(job, DONE))
    git(job.root, "stash", "-u")
    for extra in ("-wal", "-shm"):  # a killed job leaves them
        job.checkpoint_file.with_name(job.checkpoint_file.name + extra).touch()
    job.start([spec("one")], start_over=True)
    assert not list(job.state.glob("checkpoint*"))
    workers = Workers(job, DONE)
    assert run_job(job, CONFIG, ScriptedModel([]), session=workers).passed == ["one"] and workers.features == ["one"]


def test_the_checkpoint_holds_no_messages_and_is_in_no_commit(job: Job) -> None:
    during: list[str] = []

    class Look(LocalRunner):
        def run(self, argv: list[str], cwd: Path, timeout: float) -> Outcome:
            during.extend(file.name for file in job.state.glob("checkpoint*"))
            return Outcome(0, "private-output")

    write = call("write_file", path="one.py", content="NAME = 'private-content'\n")
    model = ScriptedModel([write, call("run_command", command="ls"), say("the answer"), say("two")])
    assert run_job(job, CONFIG, model, runner=Look()).passed == ["one", "two"]
    assert sorted(during) == ["checkpoint.sqlite", "checkpoint.sqlite-shm", "checkpoint.sqlite-wal"]
    saved = job.checkpoint_file.read_bytes()
    assert b"the answer" in saved and b"private-" not in saved and b"Create the file" not in saved
    assert STATE_DIR not in git(job.root, "log", "--all", "--name-only").stdout


@pytest.mark.parametrize("extra", ["", "-wal", "-shm"])
def test_the_agent_cannot_reach_the_checkpoint(job: Job, extra: str) -> None:
    path = f"{STATE_DIR}/{job.checkpoint_file.name}{extra}"
    model = ScriptedModel([call("write_file", path=path, content=""), call("read_file", path=path), say("done")])
    result = run_session(spec("one"), Workspace(job.root), CONFIG, model, runner=LocalRunner())
    errors = [str(m.content) for m in result.messages if m.type == "tool"]
    assert len(errors) == 2 and all("managed by the harness" in e for e in errors)


def test_a_job_stopped_while_it_saves_keeps_its_record(job: Job, monkeypatch: pytest.MonkeyPatch) -> None:
    write_text = Path.write_text

    def interrupted(path: Path, text: str) -> int:
        write_text(path, text[:10])
        raise KeyboardInterrupt

    monkeypatch.setattr(Path, "write_text", interrupted)
    with pytest.raises(KeyboardInterrupt):
        job.mark_passed("one", 1)
    assert [f.passes for f in job.features()] == [False, False]


def test_a_second_commit_or_mark_changes_nothing(job: Job) -> None:
    (job.root / "one.py").write_text("x = 1\n")
    first = commit(job.root, "feat: one")
    assert commit(job.root, "feat: one") == first == git(job.root, "rev-parse", "HEAD").stdout.strip()
    assert log(job) == ["feat: one", "chore: starting point for the harness"]

    assert job.mark_passed("one", 1) and job.mark_failed("two", 1, "max_steps: step limit", left_for_person=False)
    record = job.features_file.read_text()
    assert not job.mark_passed("one", 2)
    assert not job.mark_failed("two", 1, "another reason", left_for_person=True)
    assert job.features_file.read_text() == record


@pytest.mark.parametrize("step", ["finish", "fail"])
def test_a_step_that_runs_again_changes_nothing(job: Job, step: str) -> None:
    steps = Steps(job, CONFIG, Workers(job), lambda *_: None)
    (job.root / "one.py").write_text("x = 1\n")
    state: JobState = {"feature": "one", "attempt": 1, "status": "max_steps", "reason": "step limit", "answer": "Hi"}
    state |= {"last_feedback": "", "dollars": 0.0}
    getattr(steps, step)(state)
    before = log(job), job.features_file.read_text(), job.progress_file.read_text()
    getattr(steps, step)(state)
    assert (log(job), job.features_file.read_text(), job.progress_file.read_text()) == before


@pytest.mark.parametrize("blocker", ["invalid setting", "nested repository without commits"])
def test_a_feature_whose_commit_fails_is_not_passed_and_keeps_its_work(job: Job, blocker: str) -> None:
    def session(*args: Any, **kwargs: Any) -> RunResult:
        (job.root / "one.py").write_text("x = 1\n")
        if blocker == "invalid setting":
            git(job.root, "config", *FAILING_COMMIT)
        else:
            git(job.root, "init", "-q", "nested")
        return DONE

    with pytest.raises(JobError, match=r"the finished work was not committed, because git .+: .+"):
        run_job(job, CONFIG, ScriptedModel([]), session=session)
    assert (job.root / "one.py").read_text() == "x = 1\n"
    assert [(f.passes, f.attempts) for f in job.features()] == [(False, 0), (False, 0)]
    assert job.progress_file.read_text() == "# Progress\n"
    assert log(job) == ["chore: starting point for the harness"]

    git(job.root, "config", "commit.cleanup", "strip")
    if (job.root / "nested").exists():
        shutil.rmtree(job.root / "nested")
    assert run_job(job, CONFIG, ScriptedModel([]), session=Workers(job, DONE, DONE)).passed == ["one", "two"]
    assert "one.py" in git(job.root, "ls-files").stdout


@pytest.mark.parametrize("statuses", [["max_steps"], ["done", "max_steps"]], ids=["fails", "passes then fails"])
def test_job_state_survives_a_discard_whatever_gitignore_says(job: Job, statuses: list[Any]) -> None:
    results = iter(statuses)

    def session(*args: Any, **kwargs: Any) -> RunResult:
        (job.root / ".gitignore").write_text("!.harness/\n")
        return RunResult(next(results), answer="worked on it")

    job.save(job.features()[: len(statuses)])
    run_job(job, attempts(CONFIG, 1), ScriptedModel([]), session=session, runner=LocalRunner())
    assert [f.attempts for f in job.features()] == [1] * len(statuses)
    assert job.progress_file.read_text().count("worked on it") == len(statuses)
    assert ".harness" not in git(job.root, "ls-files").stdout


def test_job_state_that_is_already_tracked_survives_a_discard(job: Job) -> None:
    git(job.root, "add", "--force", ".harness")
    git(job.root, "commit", "-qm", "state in git")
    results = iter(["done", "max_steps"])

    def session(*args: Any, **kwargs: Any) -> RunResult:
        (job.root / "README.md").write_text("changed\n")
        (job.root / "new.py").write_text("x = 1\n")
        workspace_diff(Workspace(job.root))
        return RunResult(next(results), answer="worked on it")  # type: ignore[arg-type]

    run_job(job, attempts(CONFIG, 1), ScriptedModel([]), session=session, runner=LocalRunner())
    assert [(f.attempts, f.passes) for f in job.features()] == [(1, True), (1, False)]
    assert job.progress_file.read_text().count("worked on it") == 2


def test_discard_restores_changed_deleted_and_staged_files(job: Job) -> None:
    (job.root / "gone.txt").write_text("keep\n")
    commit(job.root, "feat: two files")
    (job.root / "gone.txt").unlink()
    (job.root / "README.md").write_text("changed\n")
    (job.root / "new.py").write_text("x = 1\n")
    git(job.root, "add", "-A")
    discard_changes(job.root)
    assert git(job.root, "status", "--short").stdout == ""
    assert (job.root / "gone.txt").read_text() == "keep\n" and not (job.root / "new.py").exists()


def hide_by_rule(root: Path, rules: str) -> None:
    (root / ".gitignore").write_text(rules)
    (root / "failed.log").write_text("x")
    (root / "sub").mkdir()
    (root / "sub" / "failed.log").write_text("x")


def hide_in_a_folder(root: Path) -> None:
    (root / "cache").mkdir()
    hide_by_rule(root / "cache", "*\n")


def nested_repository(root: Path, *, commits: bool) -> None:
    git(root, "init", "-q", "nested")
    (root / "nested" / ".gitignore").write_text("*\n")
    if commits:
        git(root / "nested", "commit", "-q", "--allow-empty", "-m", "first")


def write_differently(root: Path) -> None:
    (root / ".gitattributes").write_text("* text eol=crlf\n")
    (root / "README.md").unlink()


def folder_for_a_file(root: Path) -> None:
    (root / "README.md").unlink()
    nested_repository(root, commits=False)
    (root / "nested").rename(root / "README.md")


FAILED_WORK: dict[str, Callable[[Path], object]] = {
    "ignored by a new rule": lambda root: hide_by_rule(root, "*.log\n"),
    "ignored by a rule that ignores itself": lambda root: hide_by_rule(root, "*\n"),
    "ignored in a folder": hide_in_a_folder,
    "a repository without commits": lambda root: nested_repository(root, commits=False),
    "a repository with commits": lambda root: nested_repository(root, commits=True),
    "a repository in a folder": lambda root: git(root, "init", "-q", "sub/deep"),
    "other line endings": write_differently,
    "a repository instead of a file": folder_for_a_file,
}


def contents(root: Path) -> dict[str, bytes]:
    paths = [p for p in root.rglob("*") if p.relative_to(root).parts[0] not in (".git", ".harness")]
    return {str(p.relative_to(root)): p.read_bytes() if p.is_file() else b"" for p in paths}


@pytest.mark.parametrize("work", FAILED_WORK.values(), ids=FAILED_WORK)
def test_nothing_of_a_failed_attempt_is_left(job: Job, work: Callable[[Path], object]) -> None:
    before = contents(job.root)
    found = []

    def session(feature: TaskSpec, *args: Any, **kwargs: Any) -> RunResult:
        found.append(contents(job.root))
        if len(found) == 1:
            work(job.root)
            return FAILED
        return DONE

    assert run_job(job, CONFIG, ScriptedModel([]), session=session).passed == ["one", "two"]
    assert found == [before] * 3
    assert git(job.root, "ls-files").stdout.split() == ["README.md"]


def test_an_attempt_can_fail_in_an_empty_workspace(tmp_path: Path) -> None:
    job = Job(tmp_path)
    job.start([spec("one")])
    assert run_job(job, CONFIG, ScriptedModel([]), session=Workers(job, FAILED, DONE)).passed == ["one"]


def test_files_that_the_committed_rules_ignore_stay(tmp_path: Path) -> None:
    (tmp_path / ".gitignore").write_text("*.log\n")
    job = committed(tmp_path)
    job.start([spec("one")])
    (tmp_path / "new.log").write_text("x")
    (tmp_path / ".gitignore").write_text("")  # what counts is the committed one
    discard_changes(tmp_path)
    assert (tmp_path / "new.log").exists() and (tmp_path / ".gitignore").read_text() == "*.log\n"


def ignored_files(root: Path) -> None:
    """Files of a person that git does not report, by a rule in no commit."""
    for folder in (root / ".venv", root / "od[d] *name "):
        folder.mkdir()
        (folder / ".gitignore").write_text("*\n")
        (folder / "mine.txt").write_text("mine\n")
        git(root, "init", "-q", str(folder / "clone"))
        (folder / "clone" / "mine.txt").write_text("mine\n")


def test_ignored_files_from_before_the_job_stay(tmp_path: Path) -> None:
    job = committed(tmp_path)
    ignored_files(tmp_path)
    before = contents(tmp_path)
    job.start([spec("one")])
    (tmp_path / "failed.py").write_text("x")
    discard_changes(tmp_path)
    assert contents(tmp_path) == before


def remove(rule: Path) -> None:
    rule.unlink()


def change(rule: Path) -> None:
    rule.write_text("!*\n")


def replace_by_link(rule: Path) -> None:
    rule.unlink()
    rule.symlink_to("../app.py")


@pytest.mark.parametrize("spoil", [remove, change, replace_by_link])
def test_ignored_files_from_before_the_job_stay_whatever_an_attempt_does_to_their_rule(
    tmp_path: Path, spoil: Callable[[Path], None]
) -> None:
    job = committed(tmp_path)
    ignored_files(tmp_path)
    before = contents(tmp_path)
    job.start([spec("one")])
    spoil(tmp_path / ".venv" / ".gitignore")
    discard_changes(tmp_path)
    assert contents(tmp_path) == before
    assert not (tmp_path / ".venv" / ".gitignore").is_symlink()
    assert git(tmp_path, "status", "--short").stdout == ""


def test_a_job_stops_before_it_deletes_files_whose_rule_cannot_be_put_back(tmp_path: Path) -> None:
    job = committed(tmp_path)
    ignored_files(tmp_path)
    job.start([spec("one")])
    rule = tmp_path / ".venv" / ".gitignore"
    rule.unlink()
    rule.mkdir()
    with pytest.raises(NotDiscardedError, match="exists"):
        discard_changes(tmp_path)
    assert (tmp_path / ".venv" / "mine.txt").exists()


@pytest.mark.parametrize("around", [".venv", "od[d] *name "])
def test_ignored_files_stay_when_an_attempt_makes_their_folder_a_repository(tmp_path: Path, around: str) -> None:
    job = committed(tmp_path)
    ignored_files(tmp_path)
    before = contents(tmp_path)
    job.start([spec("one")])
    git(tmp_path, "init", "-q", str(tmp_path / around))
    (tmp_path / around / "failed.py").write_text("x")
    discard_changes(tmp_path)
    assert {name: text for name, text in contents(tmp_path).items() if "failed" not in name} == before


@pytest.mark.parametrize("repos", [["data"], ["data/deep"], ["data", "data/deep"]])
@pytest.mark.parametrize("rule", ["committed", "uncommitted", "exclude"])
def test_files_that_a_rule_above_ignores_stay_when_an_attempt_makes_a_repository_around_them(
    tmp_path: Path, repos: list[str], rule: str
) -> None:
    (tmp_path / "app.py").write_text("x = 1\n")
    if rule == "committed":
        (tmp_path / ".gitignore").write_text("*.db\n")
    job = committed(tmp_path)
    if rule == "uncommitted":
        (tmp_path / ".gitignore").write_text("*.db\n.gitignore\n")
    elif rule == "exclude":
        (tmp_path / ".git" / "info" / "exclude").write_text("*.db\n")
    (tmp_path / "data" / "deep").mkdir(parents=True)
    (tmp_path / "data" / "deep" / "mine.db").write_text("mine")
    job.start([spec("one")])
    for repo in repos:
        git(tmp_path, "init", "-q", str(tmp_path / repo))
        (tmp_path / repo / "failed.py").write_text("x")
    discard_changes(tmp_path)
    assert (tmp_path / "data" / "deep" / "mine.db").read_text() == "mine"
    assert not list(tmp_path.rglob("failed.py")) and git(tmp_path, "status", "--short").stdout == ""


def test_a_job_stops_before_it_deletes_files_when_the_kept_rules_are_gone(tmp_path: Path) -> None:
    job = committed(tmp_path)
    ignored_files(tmp_path)
    before = contents(tmp_path)
    job.start([spec("one")])
    shutil.rmtree(tmp_path / RULES_DIR)
    with pytest.raises(NotDiscardedError, match="is missing"):
        discard_changes(tmp_path)
    assert contents(tmp_path) == before


@pytest.mark.parametrize("inside", [True, False], ids=["to a folder in the workspace", "out of the workspace"])
def test_a_kept_rule_is_never_written_through_a_link(tmp_path: Path, inside: bool) -> None:
    root, outside = tmp_path / "ws", tmp_path / "outside"
    for folder in (root / "src", outside):
        folder.mkdir(parents=True)
    (root / "src" / "main.py").write_text("x = 1\n")
    job = committed(root)
    ignored_files(root)
    job.start([spec("one")])
    shutil.rmtree(root / ".venv")
    (root / ".venv").symlink_to(root / "src" if inside else outside)
    discard_changes(root)
    assert not (root / ".venv").is_symlink()
    assert not list(outside.iterdir()) and [p.name for p in (root / "src").iterdir()] == ["main.py"]
    assert git(root, "status", "--short").stdout == ""


@pytest.mark.parametrize("hide", [False, True], ids=["work", "work that hides itself"])
def test_work_beside_ignored_files_does_not_survive_a_failed_attempt(tmp_path: Path, hide: bool) -> None:
    (tmp_path / ".gitignore").write_text("*.log\n")
    job = committed(tmp_path)
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "a.log").write_text("mine\n")
    before = contents(tmp_path)
    job.start([spec("one")])
    found = []

    def session(*args: Any, **kwargs: Any) -> RunResult:
        found.append(contents(tmp_path))
        (tmp_path / "logs" / "failed.py").write_text("x = 1\n")
        if hide:
            (tmp_path / "logs" / ".gitignore").write_text("*\n")
        return FAILED

    run_job(job, CONFIG, ScriptedModel([]), session=session)
    assert [*found, contents(tmp_path)] == [before] * 3


def test_a_failed_attempt_is_discarded_with_any_number_of_ignored_files(tmp_path: Path) -> None:
    (tmp_path / ".gitignore").write_text("*.log\n")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "tracked.txt").write_text("x\n")  # git lists the ignored files beside it one by one
    job = committed(tmp_path)
    names = [f"{number}-{'x' * 200}.log" for number in range(12_000)]  # as arguments, over the limit of the system
    for name in names:
        (tmp_path / "data" / name).touch()
    job.start([spec("one")])
    (tmp_path / "failed.py").write_text("x = 1\n")
    discard_changes(tmp_path)
    assert not (tmp_path / "failed.py").exists()
    assert len(list((tmp_path / "data").iterdir())) == len(names) + 1


def test_ignored_files_stay_when_the_job_is_stopped_while_it_keeps_their_rules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = committed(tmp_path)
    ignored_files(tmp_path)
    before = contents(tmp_path)
    job.start([spec("one")])

    def interrupted(folder: Path, **_: Any) -> None:
        if folder.exists():
            next(folder.rglob(".gitignore")).unlink()
            raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(shutil, "rmtree", interrupted)
        with pytest.raises(KeyboardInterrupt):
            run_job(job, CONFIG, ScriptedModel([]), session=lambda *_, **__: DONE)
    run_job(job, attempts(CONFIG, 1), ScriptedModel([]), session=Workers(job, FAILED))
    assert contents(tmp_path) == before


def test_ignored_files_stay_in_a_job_from_before_their_rules_were_kept(tmp_path: Path) -> None:
    job = committed(tmp_path)
    ignored_files(tmp_path)
    before = contents(tmp_path)
    job.start([spec("one")])
    shutil.rmtree(tmp_path / RULES_DIR)
    run_job(job, attempts(CONFIG, 1), ScriptedModel([]), session=Workers(job, FAILED))
    assert contents(tmp_path) == before


def test_finished_work_that_git_ignores_survives_the_next_failure(job: Job) -> None:
    def session(feature: TaskSpec, *args: Any, **kwargs: Any) -> RunResult:
        if feature.id == "one":
            hide_by_rule(job.root, "*\n")
            return DONE
        return FAILED

    run_job(job, CONFIG, ScriptedModel([]), session=session)
    assert (job.root / "failed.log").exists() and (job.root / "sub" / "failed.log").exists()


@pytest.mark.parametrize("commits", [True, False], ids=["with commits", "without commits"])
@pytest.mark.parametrize("own", [True, False], ids=["committed workspace", "new workspace"])
def test_a_nested_repository_from_before_the_job_survives(tmp_path: Path, own: bool, commits: bool) -> None:
    job = committed(tmp_path) if own else Job(tmp_path)
    nested_repository(tmp_path, commits=commits)
    (tmp_path / "nested" / "mine.txt").write_text("mine\n")
    start_and_discard(job)
    assert (tmp_path / "nested" / "mine.txt").read_text() == "mine\n" and (tmp_path / "nested" / ".git").is_dir()


@pytest.mark.parametrize("status", ["max_steps", "rate_limited", "reset"])
def test_a_job_stops_before_it_counts_an_attempt_it_cannot_discard(job: Job, status: Any) -> None:
    def session(*args: Any, **kwargs: Any) -> RunResult:
        (job.root / "failed.py").write_text("x = 1\n")
        (job.root / ".git" / "index.lock").touch()
        return RunResult(status, last_feedback=CHECKS_FAILED)

    with pytest.raises(NotDiscardedError, match=r"were not discarded: .*index\.lock"):
        run_job(job, CONFIG, ScriptedModel([]), session=session)
    assert job.features()[0].attempts == 0 and job.progress_file.read_text() == "# Progress\n"


def test_a_job_stops_when_git_reports_no_error_but_something_is_left(nested: NestedRepo) -> None:
    nested.add_nested_commit()  # git goes back to the recorded commit only inside the nested repository
    with pytest.raises(NotDiscardedError, match="not all discarded; git status shows:\nM sub"):
        run_job(nested.job, CONFIG, ScriptedModel([]), session=Workers(nested.job, FAILED))
    assert nested.job.features()[0].attempts == 0


@pytest.mark.skipif(os.geteuid() == 0, reason="root may delete everything")
@pytest.mark.parametrize("name", ["failed.py", ".gitignore"])
def test_a_job_stops_when_files_of_a_failed_attempt_cannot_be_deleted(job: Job, name: str) -> None:
    closed = job.root / "closed"

    def session(*args: Any, **kwargs: Any) -> RunResult:
        closed.mkdir()
        (closed / name).write_text("*\n")
        closed.chmod(0o500)  # as good as a folder that a container made as root
        return FAILED

    with pytest.raises(NotDiscardedError, match="denied"):
        run_job(job, CONFIG, ScriptedModel([]), session=session)
    closed.chmod(0o700)
    assert job.features()[0].attempts == 0


def test_rate_limit_pauses_the_job_without_failing_the_feature(job: Job) -> None:
    def limited(*args: Any, **kwargs: Any) -> RunResult:
        (job.root / "half-done.py").write_text("oops")
        return RunResult("rate_limited", reason="rate limit: daily cap")

    summary = run_job(job, CONFIG, ScriptedModel([]), session=limited, runner=LocalRunner())
    assert summary.paused == "rate limit: daily cap"
    assert not summary.left_for_person and summary.remaining == ["one", "two"]
    assert job.features()[0].attempts == 0
    assert not (job.root / "half-done.py").exists()
    assert "one · paused (rate limit)" in job.progress_file.read_text()

    model = ScriptedModel([say("one"), say("two")])
    assert run_job(job, CONFIG, model, runner=LocalRunner()).passed == ["one", "two"]


def test_agent_cannot_touch_job_state_or_git(job: Job) -> None:
    model = ScriptedModel(
        [
            call("write_file", path=".harness/features.json", content="[]"),
            call("read_file", path=".git/config"),
            say("done"),
        ]
    )
    result = run_session(spec("one"), Workspace(job.root), CONFIG, model, runner=LocalRunner())
    errors = [str(m.content) for m in result.messages if m.type == "tool"]
    assert len(errors) == 2 and all("managed by the harness" in e for e in errors)
    assert len(json.loads(job.features_file.read_text())) == 2


def test_context_reset_hands_off_to_a_fresh_session(job: Job) -> None:
    write = call("write_file", path="one.py", content="x = 1\n")
    model = ScriptedModel(
        [
            used(write, 9_000),
            say("Created one.py; still need to double-check it."),  # session 1: full context, handoff
            say("one is done"),
            say("two is done"),  # session 2 finishes one, session 3 does two
        ]
    )
    summary = run_job(job, CONFIG, model, runner=LocalRunner())
    assert summary.passed == ["one", "two"]
    handoff_request = model.calls[1][-1]["content"]
    assert handoff_request.startswith("Your context is almost full")
    fresh = model.calls[2]
    assert len(fresh) == 2  # a new conversation, not the old transcript
    assert "Created one.py; still need to double-check it." in fresh[1]["content"]
    assert "Uncommitted work in progress" in fresh[1]["content"] and "one.py" in fresh[1]["content"]
    progress = job.progress_file.read_text()
    assert "handoff after a context reset (1/3)" in progress
    assert "Harness: this feature is NOT done yet" in progress


def test_resets_are_limited(job: Job) -> None:
    config = CONFIG.model_copy(
        update={"harness": CONFIG.harness.model_copy(update={"max_resets": 1, "max_attempts": 1})}
    )
    model = ScriptedModel(
        [used(call("list_files"), 9_000), say("note 1"), used(call("list_files"), 9_000), say("note 2")]
    )
    summary = run_job(job, config, model, runner=LocalRunner())
    assert summary.left_for_person["one"].startswith("reset: ")


def test_workspace_inside_another_repo_gets_its_own_repo(tmp_path: Path) -> None:
    outer = tmp_path / "outer"
    (outer / "runs" / "ws").mkdir(parents=True)
    (outer / "precious.txt").write_text("do not touch")
    git(outer, "init", "-q")
    git(outer, "add", ".")
    git(outer, "commit", "-qm", "outer")
    (outer / "uncommitted.txt").write_text("work in progress")

    job = Job(outer / "runs" / "ws")
    job.start([spec("one")])
    summary = run_job(
        job,
        CONFIG,
        ScriptedModel([call("write_file", path="one.py", content="x = 1\n"), say("ok")]),
        runner=LocalRunner(),
    )
    assert summary.passed == ["one"]
    assert git(outer, "log", "--format=%s").stdout.split("\n")[0] == "outer"
    assert (outer / "uncommitted.txt").read_text() == "work in progress"
    assert (job.root / ".git").is_dir()


def test_broken_work_is_discarded_before_the_next_session(job: Job) -> None:
    calls: list[bool] = []

    def session(*args: Any, **kwargs: Any) -> RunResult:
        calls.append((job.root / "broken.py").exists())
        if len(calls) == 1:
            (job.root / "broken.py").write_text("oops")
            return RunResult("reset", answer="Done!", last_feedback=f"{CHECKS_FAILED}\n## pytest failed")
        return RunResult("done", answer="fixed")

    summary = run_job(job, CONFIG, ScriptedModel([]), session=session, runner=LocalRunner())
    assert summary.passed == ["one", "two"]
    assert calls[1] is False  # the second session did not inherit the broken file
    assert "were discarded" in job.progress_file.read_text()


def test_harness_git_runs_no_hooks(job: Job, tmp_path_factory: pytest.TempPathFactory) -> None:
    outside = tmp_path_factory.mktemp("outside")
    ran = outside / "hook-ran"
    hooks = job.root / ".git" / "hooks"
    hooks.mkdir(exist_ok=True)
    for name in ("pre-commit", "commit-msg", "post-commit", "post-index-change"):
        (hooks / name).write_text(f"#!/bin/sh\ntouch '{ran}'\n")
        (hooks / name).chmod(0o755)
    (job.root / "one.py").write_text("x = 1\n")
    assert commit(job.root, "feat: one")
    discard_changes(job.root)
    assert not ran.exists()


def test_harness_git_runs_no_fsmonitor(job: Job, tmp_path_factory: pytest.TempPathFactory) -> None:
    outside = tmp_path_factory.mktemp("outside")
    ran = outside / "fsmonitor-ran"
    program = outside / "fsmonitor.sh"
    program.write_text(f"#!/bin/sh\ntouch '{ran}'\n")
    program.chmod(0o755)
    git(job.root, "config", "core.fsmonitor", str(program))
    (job.root / "one.py").write_text("x = 1\n")
    assert commit(job.root, "feat: one")
    discard_changes(job.root)
    assert not ran.exists()


@pytest.mark.parametrize(
    "use_git",
    [memory_context, lambda job: commit(job.root, "feat: one"), lambda job: discard_changes(job.root)],
    ids=["status", "commit", "discard"],
)
def test_harness_git_stays_out_of_nested_repositories(nested: NestedRepo, use_git: Callable[[Job], object]) -> None:
    use_git(nested.job)
    assert not nested.was_entered()


def test_the_commit_of_a_nested_repository_is_recorded(nested: NestedRepo) -> None:
    root = nested.job.root
    nested.add_nested_commit()
    workspace_diff(Workspace(root))
    assert commit(root, "feat: one")
    assert not nested.was_entered()
    assert git(root, "show", "HEAD:a.txt").stdout == "two\n"
    assert git(root, "rev-parse", "HEAD:sub").stdout == git(root / "sub", "rev-parse", "HEAD").stdout


def add_repo(path: Path) -> Path:
    path.mkdir()
    git(path, "init", "-q")
    git(path, "commit", "-q", "--allow-empty", "-m", "first")
    return path


def test_a_new_nested_repository_is_recorded_after_a_review(job: Job) -> None:
    sub = add_repo(job.root / "sub")
    assert "+Subproject commit" in workspace_diff(Workspace(job.root))
    assert commit(job.root, "feat: one")
    assert git(job.root, "rev-parse", "HEAD:sub").stdout == git(sub, "rev-parse", "HEAD").stdout


@pytest.mark.parametrize("name", ["s\rb", "s\r\nb", "s\nb"])
def test_a_nested_repository_may_have_a_line_break_in_its_name(
    job: Job, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    add_repo(job.root / name)
    assert commit(job.root, "feat: one")
    (job.root / "one.py").write_text("x = 1\n")
    trace = tmp_path_factory.mktemp("outside") / "trace"
    monkeypatch.setenv("GIT_TRACE", str(trace))
    workspace_diff(Workspace(job.root))
    assert commit(job.root, "feat: two")
    assert "GIT_DIR=.git" not in trace.read_text()  # how git starts itself inside another repository


def test_the_name_of_a_nested_repository_is_not_a_pattern(job: Job) -> None:
    add_repo(job.root / "n*")
    (job.root / "notes.txt").write_text("one\n")
    assert commit(job.root, "feat: one")
    (job.root / "notes.txt").write_text("two\n")
    assert commit(job.root, "feat: two")
    assert git(job.root, "show", "HEAD:notes.txt").stdout == "two\n"


@pytest.mark.skipif(sys.platform == "darwin", reason="macOS only allows UTF-8 names")
def test_a_file_name_that_is_not_utf8_is_committed(job: Job) -> None:
    file = job.root / os.fsdecode(b"caf\xe9.txt")
    file.write_text("one\n")
    assert commit(job.root, "feat: one")
    file.write_text("two\n")
    assert commit(job.root, "feat: two")
    assert git(job.root, "show", f"HEAD:{file.name}").stdout == "two\n"


@pytest.mark.parametrize("older_git", [False, True])
def test_only_the_git_folder_makes_the_workspace_a_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, older_git: bool
) -> None:
    if older_git:  # versions before 2.38 ignore safe.bareRepository
        monkeypatch.setattr("harness.repo.GIT_SAFETY", [])
    (tmp_path / "objects").mkdir()
    (tmp_path / "refs").mkdir()
    (tmp_path / "HEAD").write_text("ref: refs/heads/main\n")
    (tmp_path / "config").write_text(
        f"[core]\n\trepositoryformatversion = 0\n\tbare = false\n\tworktree = {tmp_path}\n"
    )
    (tmp_path / ".git").mkdir()
    with pytest.raises(RuntimeError, match="refusing to commit"):
        commit(tmp_path, "feat: one")
    Job(tmp_path).start([spec("one")])
    assert (tmp_path / ".git" / "HEAD").is_file()
    assert log(Job(tmp_path)) == ["chore: starting point for the harness"]
    (tmp_path / "one.py").write_text("x = 1\n")
    assert "+x = 1" in workspace_diff(Workspace(tmp_path))


def test_harness_git_reads_no_repository_outside_the_git_folder(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q", "--bare")
    assert git(tmp_path, "rev-parse", "--git-dir").returncode != 0


def test_workspace_diff_includes_new_files(tmp_path: Path) -> None:
    assert workspace_diff(Workspace(tmp_path)) == ""
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t"]
    (tmp_path / "a.py").write_text("x = 1\n")
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-qm", "init"], check=True)
    (tmp_path / "a.py").write_text("x = 2\n")
    (tmp_path / "b.py").write_text("y = 1\n")
    diff = workspace_diff(Workspace(tmp_path))
    assert "+x = 2" in diff and "+y = 1" in diff


def test_workspace_diff_is_valid_text_for_a_model(nested: NestedRepo) -> None:
    (nested.job.root / "a.txt").write_bytes(b"caf\xe9\n")
    assert "+caf\ufffd" in workspace_diff(Workspace(nested.job.root))


def test_workspace_diff_stays_out_of_nested_repositories(nested: NestedRepo) -> None:
    ws = Workspace(nested.job.root)
    assert "+two" in workspace_diff(ws)
    assert not nested.was_entered()
    nested.add_nested_commit()
    assert "+Subproject commit" in workspace_diff(ws)
    assert not nested.was_entered()


def research_job(root: Path) -> Job:
    job = Job(root)
    job.start([TaskSpec(id="ada", kind="research", goal="Who was Ada Lovelace?", acceptance=["cited answer"])])
    return job


def answers(*args: Any, **kwargs: Any) -> RunResult:
    return RunResult("done", "She was a mathematician.")


def test_a_research_answer_is_saved_and_committed(tmp_path: Path) -> None:
    job = research_job(tmp_path)
    assert run_job(job, CONFIG, ScriptedModel([]), session=answers).passed == ["ada"]
    saved = git(tmp_path, "show", "HEAD:research/ada.md").stdout
    assert saved == "# Who was Ada Lovelace?\n\nShe was a mathematician.\n"


@pytest.mark.parametrize(
    ("link", "target"),
    [
        ("research/ada.md", "../../outside.md"),
        ("research/ada.md", "../.harness/progress.md"),
        ("research", "../elsewhere"),
        ("research", ".git"),
    ],
)
def test_a_research_answer_stays_in_the_open_part_of_the_workspace(tmp_path: Path, link: str, target: str) -> None:
    root = tmp_path / "ws"
    root.mkdir()
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "outside.md").write_text("mine\n")
    job = research_job(root)
    (root / link).parent.mkdir(exist_ok=True)
    (root / link).symlink_to(target)
    with pytest.raises(ToolError):
        run_job(job, CONFIG, ScriptedModel([]), session=answers)
    assert (tmp_path / "outside.md").read_text() == "mine\n"
    assert job.progress_file.read_text() == "# Progress\n"
    assert not (tmp_path / "elsewhere" / "ada.md").exists() and not (root / ".git" / "ada.md").exists()
    assert job.next_open() is not None  # the answer was not saved, so the feature is still open


def committed(root: Path) -> Job:
    """A workspace that is the user's own repository, with everything committed."""
    (root / "app.py").write_text("x = 1\n")
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "mine")
    return Job(root)


@pytest.mark.parametrize("name", ["app.py", "new.py"])  # tracked, untracked
def test_start_refuses_uncommitted_work(tmp_path: Path, name: str) -> None:
    job = committed(tmp_path)
    git(tmp_path, "config", "status.showUntrackedFiles", "no")
    (tmp_path / name).write_text("my work\n")
    for start_over in (False, True):
        with pytest.raises(JobError, match="commit or stash"):
            job.start([spec("one")], start_over=start_over)
    assert (tmp_path / name).read_text() == "my work\n"
    assert not job.state.exists()


def start_and_discard(job: Job) -> None:
    """A refused start is as good as one whose first failed attempt leaves the user's files alone."""
    try:
        job.start([spec("one")])
    except JobError:
        return
    discard_changes(job.root)


@pytest.mark.parametrize("has_commit", [True, False])
@pytest.mark.parametrize("flag", ["--assume-unchanged", "--skip-worktree"])
def test_edits_that_git_status_leaves_out_survive(tmp_path: Path, flag: str, has_commit: bool) -> None:
    settings = tmp_path / "settings.py"
    settings.write_text("shared\n")
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", "-A")
    if has_commit:
        git(tmp_path, "commit", "-qm", "mine")
    git(tmp_path, "update-index", flag, "settings.py")
    settings.write_text("my own\n")
    start_and_discard(Job(tmp_path))
    assert settings.read_text() == "my own\n"


def test_edits_survive_when_git_status_fails(tmp_path: Path) -> None:
    job = committed(tmp_path)
    git(tmp_path, "config", "status.showUntrackedFiles", "unknown-to-this-git")
    (tmp_path / "app.py").write_text("my work\n")
    start_and_discard(job)
    assert (tmp_path / "app.py").read_text() == "my work\n"


def test_edits_inside_a_submodule_survive(tmp_path: Path) -> None:
    job = committed(tmp_path)
    file = add_repo(tmp_path / "sub") / "lib.py"
    file.write_text("shared\n")
    git(tmp_path / "sub", "add", "-A")
    git(tmp_path / "sub", "commit", "-qm", "lib")
    (tmp_path / ".gitmodules").write_text('[submodule "sub"]\n\tpath = sub\n\turl = ./sub\n\tignore = none\n')
    git(tmp_path, "config", "submodule.recurse", "true")
    git(tmp_path, "add", "-A")
    git(tmp_path, "submodule", "init")
    git(tmp_path, "submodule", "absorbgitdirs")
    git(tmp_path, "commit", "-qm", "add sub")
    file.write_text("my work\n")
    job.start([spec("one")])
    (tmp_path / "app.py").write_text("failed attempt\n")
    discard_changes(tmp_path)
    assert (tmp_path / "app.py").read_text() == "x = 1\n"
    assert file.read_text() == "my work\n"


def test_start_ignores_ignored_files_and_job_state(tmp_path: Path) -> None:
    (tmp_path / ".gitignore").write_text("*.log\n")
    job = committed(tmp_path)
    (tmp_path / "debug.log").write_text("noise")
    job.state.mkdir()
    (job.state / "leftover.md").write_text("old state")
    job.start([spec("one")])
    assert job.exists()


def test_start_commits_the_files_of_a_repository_without_commits(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q")
    (tmp_path / "app.py").write_text("x = 1\n")
    Job(tmp_path).start([spec("one")])
    assert "app.py" in git(tmp_path, "ls-files").stdout


def test_start_refuses_to_replace_an_unfinished_job(job: Job) -> None:
    job.mark_passed("one", 1)
    job.note("one", "passed", "keep this note")
    (job.root / "half-done.py").write_text("interrupted")  # resuming, not committing, is what helps here
    with pytest.raises(JobError, match="--resume"):
        job.start([spec("three")])
    assert [f.id for f in job.features()] == ["one", "two"]
    assert "keep this note" in job.progress_file.read_text()


def test_start_over_replaces_an_unfinished_job(job: Job) -> None:
    job.start([spec("three")], start_over=True)
    assert [f.id for f in job.features()] == ["three"]


def test_start_replaces_a_finished_job(job: Job) -> None:
    for feature in job.features():
        job.mark_passed(feature.id, 1)
    job.start([spec("three")])
    assert [f.id for f in job.features()] == ["three"]


@pytest.mark.parametrize("blocker", ["invalid setting", "nested repository without commits"])
def test_start_refuses_when_the_files_cannot_be_committed(tmp_path: Path, blocker: str) -> None:
    git(tmp_path, "init", "-q")
    (tmp_path / "app.py").write_text("x = 1\n")
    if blocker == "invalid setting":
        git(tmp_path, "config", *FAILING_COMMIT)
    else:
        git(tmp_path, "init", "-q", "nested")
    job = Job(tmp_path)
    with pytest.raises(JobError, match="did not start"):
        job.start([spec("one")])
    assert (tmp_path / "app.py").read_text() == "x = 1\n"
    assert not job.state.exists()
    assert log(job) == []


REVIEWED = CONFIG.model_copy(update={"harness": HarnessConfig(parts=without("CheckGate", "CitationGuard"))})


def test_a_rate_limited_reviewer_pauses_the_job(job: Job) -> None:
    worker = ScriptedModel([call("write_file", path="one.py", content="x = 1\n"), say("done")])
    summary = run_job(job, REVIEWED, worker, reviewer=ScriptedModel([RateLimited("daily cap")]), runner=LocalRunner())
    assert summary.paused == "daily cap" and not summary.passed and not summary.left_for_person
    assert job.features()[0].attempts == 0


def test_the_reviewer_uses_its_own_model(job: Job) -> None:
    write = call("write_file", path="one.py", content="x = 1\n")
    worker, reviewer = ScriptedModel([write, say("done")]), ScriptedModel([say('{"verdict": "approve"}')])
    run_job(job, REVIEWED, worker, reviewer=reviewer, runner=LocalRunner())
    assert "strict reviewer" in reviewer.calls[0][0]["content"]
    assert job.features()[0].passes


ADA = "https://en.wikipedia.org/wiki/Ada_Lovelace"


def handler(request: httpx.Request) -> httpx.Response:
    page = {"title": "Ada Lovelace", "extract": "She is often regarded as the first computer programmer."}
    return httpx.Response(200, json={"query": {"pages": {"1": page}}})


def test_research_job_is_gated_by_citations_and_saved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("socket.getaddrinfo", lambda *_: [(2, 1, 6, "", ("93.184.216.34", 0))])
    job = Job(tmp_path)
    job.start([TaskSpec(id="ada", kind="research", goal="Who was Ada Lovelace?", acceptance=["cited answer"])])
    model = ScriptedModel(
        [
            say("Ada was a programmer."),  # rejected: no sources
            call("fetch_page", url=ADA),
            say(f"Ada is often regarded as the first computer programmer [1].\n\nSources:\n[1] {ADA}"),
        ]
    )
    config = Config(harness=HarnessConfig(parts=without("Reviewer")))
    client = httpx.Client(transport=httpx.MockTransport(handler))

    def session(*args: Any, **kwargs: Any) -> Any:
        return run_session(*args, **kwargs, web_client=client)

    summary = run_job(job, config, model, session=session)
    assert summary.passed == ["ada"]
    assert "you have not read any source yet" in model.calls[1][-1]["content"]
    saved = (tmp_path / "research" / "ada.md").read_text()
    assert saved.startswith("# Who was Ada Lovelace?") and "[1] https://en.wikipedia.org" in saved
