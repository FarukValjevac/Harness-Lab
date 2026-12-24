import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import NestedRepo

from harness.agent import RunResult
from harness.config import Config, HarnessConfig, SandboxConfig
from harness.guides import TaskSpec
from harness.job import Job, commit, discard_changes, git
from harness.model import FakeModel, Reply, ToolCall, Usage, call, say
from harness.reviewer import workspace_diff
from harness.session import memory_context, run_job, run_session
from harness.tools.files import Workspace
from harness.tools.shell import LocalRunner

CONFIG = Config(
    sandbox=SandboxConfig(kind="local"),
    harness=HarnessConfig(checks=[], reviewer=False, check_after_edit=False),
)


def spec(id: str) -> TaskSpec:
    return TaskSpec(id=id, goal=f"Create the file {id}.py", acceptance=["the file exists"])


@pytest.fixture
def job(tmp_path: Path) -> Job:
    (tmp_path / "README.md").write_text("practice\n")
    job = Job(tmp_path)
    job.start([spec("one"), spec("two")])
    return job


def log(job: Job) -> list[str]:
    return git(job.root, "log", "--format=%s").stdout.split("\n")[:-1]


def test_features_pass_get_committed_and_noted(job: Job) -> None:
    model = FakeModel(
        [
            call("write_file", path="one.py", content="x = 1\n"),
            say("created one.py"),
            call("write_file", path="two.py", content="y = 2\n"),
            say("created two.py"),
        ]
    )
    summary = run_job(job, CONFIG, model, runner=LocalRunner())
    assert summary.passed == ["one", "two"] and not summary.failed
    assert [f.passes for f in job.features()] == [True, True]
    assert log(job) == [
        "feat(two): Create the file two.py",
        "feat(one): Create the file one.py",
        "chore: starting point for the harness",
    ]
    assert "one · passed\ncreated one.py" in job.progress_file.read_text()
    assert ".harness" not in git(job.root, "ls-files").stdout


def test_second_session_sees_notes_and_commits(job: Job) -> None:
    model = FakeModel([call("write_file", path="one.py", content="x = 1\n"), say("did one"), say("did two")])
    run_job(job, CONFIG, model, runner=LocalRunner())
    second_task = model.calls[2][1]["content"]
    assert "Notes from earlier sessions" in second_task and "did one" in second_task
    assert "feat(one): Create the file one.py" in second_task


def test_memory_can_be_switched_off(job: Job) -> None:
    config = CONFIG.model_copy(update={"harness": CONFIG.harness.model_copy(update={"memory": False})})
    model = FakeModel([say("did one"), say("did two")])
    run_job(job, config, model, runner=LocalRunner())
    assert "Notes from earlier sessions" not in model.calls[1][1]["content"]


def test_failed_feature_is_discarded_and_job_resumes(job: Job) -> None:
    def fails(*args: Any, **kwargs: Any) -> RunResult:
        (job.root / "half-done.py").write_text("oops")
        return RunResult("max_steps", reason="step limit")

    summary = run_job(job, CONFIG, FakeModel([]), session=fails, runner=LocalRunner())
    assert summary.failed == ["one"] and summary.remaining == ["two"]
    assert not (job.root / "half-done.py").exists()
    assert job.features()[0].attempts == 1 and not job.features()[0].passes

    model = FakeModel([say("one"), say("two")])
    assert run_job(job, CONFIG, model, runner=LocalRunner()).passed == ["one", "two"]


def test_rate_limit_pauses_the_job_without_failing_the_feature(job: Job) -> None:
    def limited(*args: Any, **kwargs: Any) -> RunResult:
        (job.root / "half-done.py").write_text("oops")
        return RunResult("rate_limited", reason="rate limit: daily cap")

    summary = run_job(job, CONFIG, FakeModel([]), session=limited, runner=LocalRunner())
    assert summary.paused == "rate limit: daily cap"
    assert not summary.failed and summary.remaining == ["one", "two"]
    assert job.features()[0].attempts == 0
    assert not (job.root / "half-done.py").exists()
    assert "one · paused (rate limit)" in job.progress_file.read_text()

    model = FakeModel([say("one"), say("two")])
    assert run_job(job, CONFIG, model, runner=LocalRunner()).passed == ["one", "two"]


def test_agent_cannot_touch_job_state_or_git(job: Job) -> None:
    model = FakeModel(
        [
            call("write_file", path=".harness/features.json", content="[]"),
            call("read_file", path=".git/config"),
            say("done"),
        ]
    )
    result = run_session(spec("one"), Workspace(job.root), CONFIG, model, runner=LocalRunner())
    errors = [m["content"] for m in result.messages if m["role"] == "tool"]
    assert all("managed by the harness" in e for e in errors)
    assert len(json.loads(job.features_file.read_text())) == 2


def big(reply: Reply) -> Reply:
    return Reply(reply.content, reply.tool_calls, Usage(prompt_tokens=9_000))


def test_context_reset_hands_off_to_a_fresh_session(job: Job) -> None:
    write = Reply(tool_calls=[ToolCall("c", "write_file", {"path": "one.py", "content": "x = 1\n"})])
    model = FakeModel(
        [
            big(write),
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
    config = CONFIG.model_copy(update={"harness": CONFIG.harness.model_copy(update={"max_resets": 1})})
    model = FakeModel([big(call("list_files")), say("note 1"), big(call("list_files")), say("note 2")])
    summary = run_job(job, config, model, runner=LocalRunner())
    assert summary.failed == ["one"]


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
        job, CONFIG, FakeModel([call("write_file", path="one.py", content="x = 1\n"), say("ok")]), runner=LocalRunner()
    )
    assert summary.passed == ["one"]
    assert git(outer, "log", "--format=%s").stdout.split("\n")[0] == "outer"
    assert (outer / "uncommitted.txt").read_text() == "work in progress"
    assert (job.root / ".git").is_dir()


def test_broken_work_is_discarded_before_the_next_session(job: Job) -> None:
    from harness.checks import CHECKS_FAILED

    calls: list[bool] = []

    def session(*args: Any, **kwargs: Any) -> RunResult:
        calls.append((job.root / "broken.py").exists())
        if len(calls) == 1:
            (job.root / "broken.py").write_text("oops")
            return RunResult("reset", answer="Done!", last_feedback=f"{CHECKS_FAILED}\n## pytest failed")
        return RunResult("done", answer="fixed")

    summary = run_job(job, CONFIG, FakeModel([]), session=session, runner=LocalRunner())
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


def test_a_new_nested_repository_is_recorded_after_a_review(job: Job) -> None:
    sub = job.root / "sub"
    sub.mkdir()
    git(sub, "init", "-q")
    git(sub, "commit", "-q", "--allow-empty", "-m", "first")
    assert "+Subproject commit" in workspace_diff(Workspace(job.root))
    assert commit(job.root, "feat: one")
    assert git(job.root, "rev-parse", "HEAD:sub").stdout == git(sub, "rev-parse", "HEAD").stdout
