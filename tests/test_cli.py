import errno
import json
import os
import shutil
import signal
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import without
from langchain_core.exceptions import ModelError
from langchain_core.messages import AIMessage
from langchain_core.messages.tool import invalid_tool_call
from scripted import ScriptedModel, Step, call, say

from harness import __version__
from harness.cli import console, main
from harness.config import Config, HarnessConfig
from harness.evals import EvalStopped
from harness.grading import Suite
from harness.job import Job, JobSummary, run_job
from harness.models import Unavailable
from harness.parts.tools import SandboxError
from harness.repo import commit, discard_changes, git
from harness.task import load_task
from harness.tools.shell import LocalRunner, Outcome

ROOT = Path(__file__).parent.parent
EVAL = ["eval", "--suite", str(ROOT / "practice/easy"), "--configs", str(ROOT / "evals.toml")]


def test_help_runs(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "harness" in capsys.readouterr().out


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--version"])
    assert __version__ in capsys.readouterr().out


def use_model(monkeypatch: pytest.MonkeyPatch, model: Callable[[], ScriptedModel]) -> None:
    monkeypatch.setattr("harness.models.chat_model", lambda *_: model())


def ping_with(monkeypatch: pytest.MonkeyPatch, *replies: Step) -> ScriptedModel:
    model = ScriptedModel(list(replies))
    use_model(monkeypatch, lambda: model)
    monkeypatch.setattr("harness.cli.load_config", Config)
    return model


def test_ping_passes_when_the_model_calls_the_tool(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ping_with(monkeypatch, call("add", a=2, b=3))
    assert main(["ping"]) == 0
    assert capsys.readouterr().out == "worker · ollama · harness-coder: ✓\n"


def test_ping_fails_when_the_model_answers_in_text(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ping_with(monkeypatch, say("2 + 3 = 5"))
    assert main(["ping"]) == 1
    err = capsys.readouterr().err
    assert "answered in text" in err and "2 + 3 = 5" in err


def test_ping_fails_on_unusable_tool_arguments(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = AIMessage("", invalid_tool_calls=[invalid_tool_call(name="add", args="{a: 2", id="c1", error=None)])
    ping_with(monkeypatch, broken)
    assert main(["ping"]) == 1
    assert "unusable arguments" in capsys.readouterr().err


def test_ping_accepts_a_tool_call_written_as_text(monkeypatch: pytest.MonkeyPatch) -> None:
    ping_with(monkeypatch, say('{"name": "add", "arguments": {"a": 2, "b": 3}}'))
    assert main(["ping"]) == 0


def test_ping_repairs_no_reply_when_a_run_would_not(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ping_with(monkeypatch, say('{"name": "add", "arguments": {"a": 2, "b": 3}}'))
    config = Config(harness=HarnessConfig(parts=without("ToolRepair")))
    monkeypatch.setattr("harness.cli.load_config", lambda: config)
    assert main(["ping"]) == 1
    assert "answered in text" in capsys.readouterr().err


@pytest.mark.parametrize("command", [["ping"], EVAL, ["run", "ws", "--task", "task.toml"]], ids=lambda c: c[0])
@pytest.mark.parametrize(
    ("text", "errors"),
    [
        ("harness = 3\nmodel = 1", ["harness: Input should be a valid dict", "model: Extra inputs"]),
        ("[harness", ["Expected ']'"]),
    ],
    ids=["settings", "no toml"],
)
def test_wrong_settings_are_an_error_message(
    ws: Path, capsys: pytest.CaptureFixture[str], command: list[str], text: str, errors: list[str]
) -> None:
    (ws.parent / "harness.toml").write_text(text)
    assert main(command) == 2
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == len(errors)
    assert all(line.startswith(f"error: harness.toml: {error}") for line, error in zip(lines, errors, strict=True))


@pytest.mark.parametrize("text", ['[[config]]\nname = "mine"\nreviewer = false\n', None], ids=["v1", "missing"])
def test_wrong_eval_configurations_are_an_error_message(
    ws: Path, capsys: pytest.CaptureFixture[str], text: str | None
) -> None:
    path = ws.parent / "mine.toml"
    if text:
        path.write_text(text)
    assert main([*EVAL[:-1], str(path)]) == 2
    error = capsys.readouterr().err
    assert error.startswith(f"error: {path}: ") and ('drop = ["Reviewer"]' if text else "No such file") in error


def ping_roles(monkeypatch: pytest.MonkeyPatch, **steps: Step) -> None:
    """Every role gets a hosted model named after it, which answers with the role's step."""
    models = {role: {"provider": "openrouter", "model": f"{role}-model"} for role in steps}
    config = Config.model_validate({"models": models})
    scripts = {f"{role}-model": [step] for role, step in steps.items()}
    monkeypatch.setattr("harness.cli.load_config", lambda: config)
    monkeypatch.setattr("harness.models.chat_model", lambda table, _: ScriptedModel(scripts[table.model]))


def test_ping_prints_one_line_per_configured_role(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ping_roles(monkeypatch, worker=call("add", a=2, b=3), reviewer=call("add", a=2, b=3))
    assert main(["ping"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "worker · openrouter · worker-model: ✓",
        "reviewer · openrouter · reviewer-model: ✓",
    ]


def test_ping_checks_every_role_after_one_fails(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ping_roles(
        monkeypatch,
        worker=ModelError("cannot reach\nthe server"),
        reviewer=say("5"),
        judge=say("five"),
        screener=call("add", a=2, b=3),
    )
    assert main(["ping"]) == 1
    out, err = capsys.readouterr()
    assert out == "screener · openrouter · screener-model: ✓\n"
    worker, reviewer, judge, hint = err.splitlines()
    assert worker == "worker · openrouter · worker-model: ✗ cannot reach the server"
    assert reviewer.startswith("reviewer · openrouter · reviewer-model: ✗ the model answered in text")
    assert judge.startswith("judge · openrouter · judge-model: ✗ the model answered in text")
    assert "supports tool calling" in hint


def test_ping_checks_the_other_roles_when_a_model_cannot_be_built(
    ws: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    (ws.parent / "harness.toml").write_text(
        '[models.worker]\nprovider = "openai-compatible"\nmodel = "a"\n'
        '[models.judge]\nprovider = "openai-compatible"\nmodel = "b"\n' + REVIEWER
    )
    assert main(["ping"]) == 1
    worker, judge, reviewer = capsys.readouterr().err.splitlines()
    assert worker == "worker · openai-compatible · a: ✗ provider 'openai-compatible' needs base_url"
    assert judge == "judge · openai-compatible · b: ✗ provider 'openai-compatible' needs base_url"
    assert reviewer.startswith("reviewer · anthropic · claude-x: ✗") and "set ANTHROPIC_API_KEY" in reviewer


CUT_KEY = "sk-" + "a1" * 20
"""A provider's long error is cut, and may end in the middle of the key."""


@pytest.mark.parametrize(
    ("key", "error", "shown"),
    [
        ("made-up-key\n", "HTTP 401: made-up-key is not valid", "HTTP 401: [redacted] is not valid"),
        (f"{CUT_KEY}-end", f"HTTP 401: no access for {CUT_KEY}", "HTTP 401: no access for [redacted]"),
    ],
)
def test_ping_never_prints_a_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], key: str, error: str, shown: str
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", key)
    ping_roles(monkeypatch, worker=ModelError(error))
    assert main(["ping"]) == 1
    assert capsys.readouterr().err == f"worker · openrouter · worker-model: ✗ {shown}\n"


def test_ping_names_an_error_without_a_text(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ping_roles(monkeypatch, worker=ModelError())
    assert main(["ping"]) == 1
    assert capsys.readouterr().err.endswith("✗ ModelError\n")


@pytest.mark.parametrize("command", [["ping"], EVAL, ["run", "ws", "--task", "task.toml"]], ids=lambda c: c[0])
def test_a_missing_key_is_named_before_anything_starts(
    ws: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], command: list[str]
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    (ws.parent / "harness.toml").write_text('[models.worker]\nprovider = "anthropic"\nmodel = "claude-x"\n')
    assert main(command) != 0
    assert "set ANTHROPIC_API_KEY" in capsys.readouterr().err
    assert not Job(ws).exists()


REVIEWER = '[models.reviewer]\nprovider = "anthropic"\nmodel = "claude-x"\n'
SCREENER = '[models.screener]\nprovider = "anthropic"\nmodel = "claude-y"\n'


@pytest.mark.parametrize(
    ("command", "runs"),
    [(["run", "ws", "--task", "task.toml"], "run_job"), ([*EVAL, "--only", "bare,full"], "run_eval")],
    ids=["run", "eval"],
)
def test_the_tables_of_the_reviewer_and_the_screener_name_their_models(
    ws: Path, monkeypatch: pytest.MonkeyPatch, command: list[str], runs: str
) -> None:
    class Started(Exception):
        pass

    def start(*_: Any, reviewer: ScriptedModel, screener: ScriptedModel, **__: Any) -> None:
        raise Started(reviewer.name, screener.name)

    parts = '[harness]\nparts = ["Budget", "Reviewer", "Screener"]\n'
    (ws.parent / "harness.toml").write_text(REVIEWER + SCREENER + parts)
    monkeypatch.setattr("harness.models.chat_model", lambda config, _: ScriptedModel([], name=config.model))
    monkeypatch.setattr(f"harness.cli.{runs}", start)
    with pytest.raises(Started, match=r"claude-x.*claude-y"):
        main(command)


def test_the_console_names_what_the_screener_did_not_pass(capsys: pytest.CaptureFixture[str]) -> None:
    for verdict in ("clean", "flagged", "not screened"):
        console("screen", {"tool": "read_file", "verdict": verdict, "detail": "", "call": None})
    assert capsys.readouterr().out == "  screen: read_file flagged\n  screen: read_file not screened\n"


def test_eval_runs_the_easy_tasks_by_default(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def start(suite: Suite, *_: Any, **__: Any) -> None:
        assert suite.root == Path("practice/easy") and len(suite.tasks()) == 12
        raise EvalStopped("started")

    monkeypatch.chdir(ROOT)
    monkeypatch.setattr("harness.cli.load_config", Config)
    monkeypatch.setattr("harness.cli.run_eval", start)
    assert main(["eval", "--runs", str(tmp_path), "--results", str(tmp_path)]) == 1


@pytest.mark.parametrize("workers", ["0", "-1", "many"])
def test_eval_needs_at_least_one_worker(capsys: pytest.CaptureFixture[str], workers: str) -> None:
    with pytest.raises(SystemExit):
        main([*EVAL, "--workers", workers])
    assert "argument --workers" in capsys.readouterr().err


@pytest.mark.parametrize("command", [["run", "ws", "--task", "task.toml"], [*EVAL, "--only", "bare"]])
def test_a_part_that_is_off_needs_no_key(ws: Path, monkeypatch: pytest.MonkeyPatch, command: list[str]) -> None:
    def rate_limited(*_: Any, **__: Any) -> None:
        raise EvalStopped("started")

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr("harness.cli.run_eval", rate_limited)
    (ws.parent / "harness.toml").write_text(f'{REVIEWER}{SCREENER}\n[harness]\nparts = ["Budget"]\n')
    assert main(command) == (0 if command[0] == "run" else 1)


def test_the_command_line_starts_without_a_provider_sdk() -> None:
    sdks = {"anthropic", "openai", "langchain_anthropic", "langchain_openai"}
    code = f"import sys, harness.cli; print(sorted({sdks} & sys.modules.keys()))"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "[]"


def test_trace_prints_summary_line_and_html_path(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run_dir = tmp_path / "run-1"
    run_dir.mkdir()
    records = [
        {"event": "model", "step": 1, "prompt_tokens": 100, "completion_tokens": 25, "elapsed_s": 1.0},
        {
            "event": "tool",
            "step": 1,
            "name": "list_files",
            "arguments": {},
            "ok": True,
            "output": "a.py",
            "elapsed_s": 1.5,
        },
        {
            "event": "tool",
            "step": 1,
            "name": "read_file",
            "arguments": {},
            "ok": False,
            "output": "missing",
            "elapsed_s": 2.0,
        },
        {"event": "model", "step": 2, "prompt_tokens": 150, "completion_tokens": 45, "elapsed_s": 8.4},
    ]
    trace_file = run_dir / "trace.jsonl"
    trace_file.write_text("\n".join(json.dumps(r) for r in records) + "\n")

    assert main(["trace", str(run_dir)]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines == [
        "2 model calls · 2 tool calls (1 failed) · 320 tokens · unknown cost · 8s",
        str(run_dir / "trace.html"),
    ]
    page = (run_dir / "trace.html").read_text()
    assert "<span>2 model calls</span>" in page
    assert "<span>2 tool calls (1 failed)</span>" in page
    assert "<span>320 tokens</span>" in page
    assert "<span>8s</span>" in page


def test_run_replaces_an_unfinished_job_only_when_asked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ping_with(monkeypatch)
    monkeypatch.setattr("harness.cli.run_job", lambda *_args, **_kwargs: JobSummary())
    workspace = tmp_path / "ws"
    workspace.mkdir()
    task = tmp_path / "task.toml"
    command = ["run", str(workspace), "--task", str(task), "--runs", str(tmp_path / "runs")]
    for id in ("first", "second"):
        task.write_text(f'id = "{id}"\ngoal = "Create a file"\nacceptance = ["a"]\n')
        assert main(command) == (0 if id == "first" else 2)
    err = capsys.readouterr().err
    assert err.startswith("error: ") and "--resume" in err and "--start-over" in err
    assert Job(workspace).features()[0].id == "first"

    assert main([*command, "--start-over"]) == 0
    assert Job(workspace).features()[0].id == "second"


def test_run_explains_that_the_checks_cannot_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class Broken(LocalRunner):
        def run(self, argv: list[str], cwd: Path, timeout: float) -> Outcome:
            raise SandboxError("could not build the sandbox image")

    ping_with(monkeypatch, call("write_file", path="one.py", content="x = 1\n"), say("done"))
    monkeypatch.setattr("harness.agent.make_runner", lambda _: Broken())
    workspace, task = tmp_path / "ws", tmp_path / "task.toml"
    workspace.mkdir()
    task.write_text('id = "one"\ngoal = "Create the file one.py"\nacceptance = ["it exists"]\n')
    assert main(["run", str(workspace), "--task", str(task), "--runs", str(tmp_path / "runs")]) == 1
    out, error = capsys.readouterr()
    assert error.startswith("error: could not build the sandbox image\n")
    assert error.endswith(f"\nresume later: harness run {workspace} --resume\n")
    assert f"trace: {next(tmp_path.glob('runs/*/trace.html'))}" in out
    feature = Job(workspace).next_open()
    assert feature is not None and feature.attempts == 0 and (workspace / "one.py").exists()


def test_run_explains_that_the_work_was_not_committed(ws: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    ping_with(monkeypatch, call("write_file", path="nested/one.py", content="x = 1\n"), say("done"))
    monkeypatch.setattr("harness.cli.load_config", lambda: Config(harness=HarnessConfig(parts=["Budget"])))
    monkeypatch.setattr("harness.cli.run_job", run_job)

    def nested(root: Path, message: str) -> str:
        git(root / "nested", "init", "-q")
        return commit(root, message)

    monkeypatch.setattr("harness.job.commit", nested)
    assert main(["run", "ws", "--task", "task.toml"]) == 1
    error = capsys.readouterr().err
    assert error.startswith("error: the finished work was not committed, because git did not add ")
    assert "nested/" in error and "still in the workspace" in error and error.endswith("run ws --resume\n")


def test_run_says_what_to_do_when_a_failed_attempt_was_not_discarded(
    ws: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    def locked(root: Path) -> None:
        (root / ".git" / "index.lock").touch()
        discard_changes(root)

    ping_with(monkeypatch, RuntimeError("a bug"))
    monkeypatch.setattr("harness.job.discard_changes", locked)
    monkeypatch.setattr("harness.cli.load_config", lambda: Config(harness=HarnessConfig(parts=["Budget"])))
    monkeypatch.setattr("harness.cli.run_job", run_job)
    assert main(["run", "ws", "--task", "task.toml"]) == 1
    error = capsys.readouterr().err
    assert "were not discarded" in error and "index.lock" in error
    assert "put the workspace back to its last commit" in error and "Its work so far" not in error


def test_run_pauses_when_the_model_is_not_available(ws: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    ping_with(monkeypatch, Unavailable("HTTP 401: bad key; check the API key"))
    monkeypatch.setattr("harness.cli.run_job", run_job)
    assert main(["run", "ws", "--task", "task.toml"]) == 1
    out = capsys.readouterr().out
    assert "paused: HTTP 401: bad key; check the API key\nresume later: harness run ws --resume" in out


def test_run_stopped_with_ctrl_c_says_how_to_resume(ws: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    class CtrlC(LocalRunner):
        def run(self, argv: list[str], cwd: Path, timeout: float) -> Outcome:
            signal.raise_signal(signal.SIGINT)
            return super().run(argv, cwd, timeout)

    config = Config(harness=HarnessConfig(parts=["Budget"]))
    ping_with(monkeypatch, call("run_command", command="ls"), say("did it"))
    monkeypatch.setattr("harness.cli.load_config", lambda: config)
    monkeypatch.setattr("harness.agent.make_runner", lambda _: CtrlC())
    monkeypatch.setattr("harness.cli.run_job", run_job)
    assert main(["run", "ws", "--task", "task.toml"]) == 130
    assert capsys.readouterr().err == "\nstopped; resume later: harness run ws --resume\n"

    assert main(["run", "ws", "--resume"]) == 0
    assert "one: passed after 1 attempt" in capsys.readouterr().out


def test_run_stopped_before_there_is_a_job_does_not_offer_to_resume(
    ws: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    def stopped(path: Path) -> None:
        raise KeyboardInterrupt

    ping_with(monkeypatch)
    monkeypatch.setattr("harness.cli.load_task", stopped)
    assert main(["run", "ws", "--task", "task.toml"]) == 130
    assert capsys.readouterr().err == "\nstopped\n"


def test_run_lists_the_features_left_for_a_person_and_why(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    ping_with(monkeypatch, RuntimeError("a bug"), RuntimeError("a bug"), say("did two"))
    monkeypatch.setattr("harness.cli.load_config", lambda: Config(harness=HarnessConfig(parts=["Budget"])))
    (tmp_path / "ws").mkdir()
    for id in ("one", "two"):
        Path(f"{id}.toml").write_text(f'id = "{id}"\ngoal = "Create a file"\nacceptance = ["a"]\n')
    assert main(["run", "ws", "--task", "one.toml", "--task", "two.toml"]) == 1
    out = capsys.readouterr().out
    assert "one: left for a person after 2 attempts (crash: RuntimeError: a bug)\ntwo: passed after 1 attempt\n" in out


def test_an_answer_that_cannot_be_saved_is_still_in_the_trace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    ping_with(monkeypatch, say("Ada was a programmer."))
    config = Config(harness=HarnessConfig(parts=without("CitationGuard", "Reviewer")))
    monkeypatch.setattr("harness.cli.load_config", lambda: config)
    workspace, task = tmp_path / "ws", tmp_path / "task.toml"
    workspace.mkdir()
    (tmp_path / "outside").mkdir()
    (workspace / "research").symlink_to(tmp_path / "outside")
    task.write_text('id = "ada"\nkind = "research"\ngoal = "Who was Ada Lovelace?"\nacceptance = ["an answer"]\n')
    assert main(["run", str(workspace), "--task", str(task)]) == 1
    out, error = capsys.readouterr()
    assert "is outside the workspace" in error and "What the agent answered is in the trace" in error
    page = next(Path("runs").glob("*/trace.html"))
    assert f"trace: {page}" in out and "Ada was a programmer." in page.read_text()
    feature = Job(workspace).next_open()
    assert feature is not None and feature.attempts == 0


def test_run_rejects_start_over_with_resume(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stopped:
        main(["run", str(tmp_path), "--resume", "--start-over"])
    assert stopped.value.code == 2
    assert "not allowed with" in capsys.readouterr().err


@pytest.fixture
def ws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A workspace next to the current directory, and a task in task.toml."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "task.toml").write_text('id = "one"\ngoal = "Create the file one.py"\nacceptance = ["it exists"]\n')
    (tmp_path / "ws" / "sub").mkdir(parents=True)
    monkeypatch.setattr("harness.cli.run_job", lambda *args, **kwargs: JobSummary(passed=["one"]))
    return tmp_path / "ws"


def test_run_refuses_settings_inside_the_workspace(
    ws: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    settings, task, traces = ws / "sub" / "harness.toml", str(ws.parent / "task.toml"), str(ws.parent / "runs")
    settings.touch()
    monkeypatch.chdir(ws / "sub")
    assert main(["run", str(ws), "--task", task, "--runs", traces]) == 2
    assert "harness.toml is inside the workspace; keep it in a folder outside" in capsys.readouterr().err

    settings.rename(ws.parent / "kept.toml")
    settings.symlink_to(ws.parent / "kept.toml")
    assert main(["run", str(ws), "--task", task, "--runs", traces]) == 2

    (ws / "settings.toml").touch()
    (ws.parent / "harness.toml").symlink_to(ws / "settings.toml")
    monkeypatch.chdir(ws.parent)
    assert main(["run", str(ws), "--task", task]) == 2
    assert not (ws / ".harness").exists()

    (ws.parent / "harness.toml").unlink()
    (ws.parent / "harness.toml").touch()
    assert main(["run", str(ws), "--task", task]) == 0


def test_run_refuses_a_traces_folder_inside_the_workspace(
    ws: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (ws / "out").symlink_to(ws.parent)
    (ws.parent / "alias").symlink_to(ws / "sub")
    (ws / "sub" / "out").symlink_to(ws.parent)
    for traces in ("ws/runs", "ws", "ws/out/runs", "alias/runs", "alias/out/runs", "alias/../runs"):
        assert main(["run", "ws", "--task", "task.toml", "--runs", traces]) == 2, traces
        assert f"the traces folder {traces} is inside the workspace; choose one outside" in capsys.readouterr().err
    monkeypatch.chdir(ws)
    assert main(["run", ".", "--task", "../task.toml"]) == 2
    assert not (ws / ".harness").exists()
    assert main(["run", ".", "--task", "../task.toml", "--runs", "../runs"]) == 0
    assert main(["run", ".", "--task", "../task.toml", "--start-over", "--runs", "../ws/../runs"]) == 0


@pytest.mark.parametrize("target", ["ws/out", "ws/loop"])
def test_run_follows_every_link_on_the_way_to_the_traces(
    ws: Path, capsys: pytest.CaptureFixture[str], target: str
) -> None:
    (ws.parent / "elsewhere").mkdir()
    (ws / "out").symlink_to("../elsewhere")
    (ws / "loop").symlink_to("loop")
    (ws.parent / "runs").symlink_to(target)
    assert main(["run", "ws", "--task", "task.toml"]) == 2
    assert "the traces folder runs is inside the workspace" in capsys.readouterr().err
    assert not list((ws.parent / "elsewhere").iterdir())


def test_run_follows_every_link_on_the_way_to_the_settings(ws: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (ws.parent / "kept.toml").touch()
    (ws / "settings.toml").symlink_to("../kept.toml")
    (ws.parent / "harness.toml").symlink_to("ws/settings.toml")
    assert main(["run", "ws", "--task", "task.toml"]) == 2
    assert "harness.toml is inside the workspace" in capsys.readouterr().err


@pytest.mark.parametrize(
    "command",
    [["ping"], EVAL, ["run"]],
    ids=lambda command: command[0],
)
def test_settings_in_the_folder_of_a_job_are_refused(
    ws: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], command: list[str]
) -> None:
    use_model(monkeypatch, lambda: pytest.fail("the settings were used"))
    if command[0] == "run":
        command = [
            "run",
            str(ws.parent / "ws2"),
            "--task",
            str(ws.parent / "task.toml"),
            "--runs",
            str(ws.parent / "runs"),
        ]
    (ws.parent / "ws2").mkdir()
    (ws.parent / "elsewhere").mkdir()
    Job(ws).start([load_task(ws.parent / "task.toml")])
    (ws / "harness.toml").touch()
    (ws / "sub" / "harness.toml").touch()
    (ws.parent / "elsewhere" / "harness.toml").symlink_to(ws / "harness.toml")
    for folder in (ws, ws / "sub", ws.parent / "elsewhere"):
        monkeypatch.chdir(folder)
        assert main(command) == 2, folder
        assert f"harness.toml is in {ws}, where a job has run" in capsys.readouterr().err
    assert not (ws.parent / "ws2" / ".harness").exists()


@pytest.mark.parametrize(
    ("command", "folder"),
    [
        (["run", "../ws2", "--task", "../task.toml"], "runs"),
        ([*EVAL, "--results", "../results"], "runs"),
        ([*EVAL, "--runs", "../runs"], "results"),
        (["lessons"], "runs"),
        (["trace", "runs/a"], "runs/a/trace.jsonl"),
        (["trace", "../alias/a"], "../alias/a/trace.jsonl"),
    ],
    ids=["run", "eval runs", "eval results", "lessons", "trace", "trace through a link"],
)
def test_nothing_is_written_to_the_folder_of_a_job(
    ws: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], command: list[str], folder: str
) -> None:
    use_model(monkeypatch, lambda: ScriptedModel([]))
    monkeypatch.setattr("harness.cli.run_eval", lambda *args, **kwargs: None)
    kept, elsewhere = ws.parent / "notes.md", ws.parent / "elsewhere"
    kept.write_text("notes")
    elsewhere.mkdir()
    (ws.parent / "ws2").mkdir()
    (ws.parent / "alias").symlink_to("ws/runs")
    Job(ws).start([load_task(ws.parent / "task.toml")])
    if command[0] in ("lessons", "trace"):
        (ws / "runs" / "a").mkdir(parents=True)
        (ws / "runs" / "a" / "trace.jsonl").write_text(
            '{"event": "stop", "status": "max_steps", "reason": "limit", "steps": 1, "elapsed_s": 2, "tokens": 3}\n'
        )
        (ws / "runs" / "failures.md").symlink_to(kept)
        (ws / "runs" / "a" / "trace.html").symlink_to(kept)
    else:
        (ws / folder).symlink_to(elsewhere)
    monkeypatch.chdir(ws)
    assert main(command) == 2
    assert f"{folder} is in {ws}, where a job has run" in capsys.readouterr().err
    assert kept.read_text() == "notes"
    assert not list(elsewhere.iterdir())


def test_settings_are_read_again_once_the_job_state_is_removed(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    Job(ws).start([load_task(ws.parent / "task.toml")])
    monkeypatch.chdir(ws)
    replies = [call("add", a=2, b=3)]
    use_model(monkeypatch, lambda: ScriptedModel(list(replies)))
    assert main(["ping"]) == 0  # no harness.toml: nothing is read from here
    (ws / "harness.toml").touch()
    assert main(["ping"]) == 2
    shutil.rmtree(ws / ".harness")
    assert main(["ping"]) == 0


@pytest.mark.parametrize("options", [["--task", "task.toml"], ["--task", "task.toml", "--start-over"], ["--resume"]])
@pytest.mark.parametrize("workspace", ["ws/app", "ws/deep/er", "ws/new", "ws/out", "alias", "ws/out/../other"])
def test_run_refuses_a_workspace_below_the_folder_of_another_job(
    ws: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    workspace: str,
    options: list[str],
) -> None:
    other = ws.parent / "other"
    for folder in (ws / "app", ws / "deep" / "er", other):
        folder.mkdir(parents=True)
    (ws / "out").symlink_to(other)
    (ws.parent / "alias").symlink_to("ws/app")
    for folder in (ws / "app", ws / "deep" / "er", other, ws):
        Job(folder).start([load_task(ws.parent / "task.toml")])
    before = {path: path.lstat().st_mtime_ns for path in ws.parent.rglob("*")}
    use_model(monkeypatch, lambda: ScriptedModel([]))
    monkeypatch.setattr("harness.repo.subprocess.run", lambda *_, **__: pytest.fail("git was used"))
    monkeypatch.setattr("harness.cli.run_job", lambda *_, **__: pytest.fail("the job went on"))

    assert main(["run", workspace, *options]) == 2
    error = capsys.readouterr().err
    assert error.startswith(f"error: {workspace} is below {ws}, ") and f"delete {ws / '.harness'}" in error
    assert {path: path.lstat().st_mtime_ns for path in ws.parent.rglob("*")} == before


@pytest.mark.parametrize(
    ("link", "workspace"),
    [("ws/sub/.harness", "ws/sub"), ("ws/sub/.harness", "ws/sub/deeper"), ("ws/long", "ws/long")],
)
@pytest.mark.parametrize("start", ["", "/"])
def test_run_refuses_a_workspace_below_another_job_whatever_the_links_there(
    ws: Path, capsys: pytest.CaptureFixture[str], link: str, workspace: str, start: str
) -> None:
    Job(ws).start([load_task(ws.parent / "task.toml")])
    Path(link).symlink_to(start + "x" * 300)  # longer than a file name can be
    assert main(["run", workspace, "--task", "task.toml"]) == 2
    assert f"error: {workspace} is below {ws}, " in capsys.readouterr().err


@pytest.mark.parametrize("link", ["ws/sub/.harness", "ws/long"])
@pytest.mark.parametrize("start", ["", "/"])
def test_traces_below_a_job_are_refused_whatever_the_links_there(
    ws: Path, capsys: pytest.CaptureFixture[str], link: str, start: str
) -> None:
    Job(ws).start([load_task(ws.parent / "task.toml")])
    Path(link).symlink_to(start + "x" * 300)
    traces = link.removesuffix("/.harness")
    assert main(["lessons", traces]) == 2
    assert f"error: {traces} is in {ws}, " in capsys.readouterr().err


def close(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Let nothing in a folder be found by its full path: what a folder without rights does, but also for root."""

    def closed(look: Callable[..., os.stat_result]) -> Callable[..., os.stat_result]:
        def look_from_outside(path: Any, *args: Any, **options: Any) -> os.stat_result:
            if not isinstance(path, int) and folder in Path(path).parents:
                raise PermissionError(errno.EACCES, "Permission denied", str(path))
            return look(path, *args, **options)

        return look_from_outside

    monkeypatch.setattr(os, "stat", closed(os.stat))
    monkeypatch.setattr(os, "lstat", closed(os.lstat))


@pytest.mark.parametrize(
    "command",
    [
        ["lessons"],
        ["lessons", "link/../../../runs"],
        ["lessons", "--workspace", "."],
        ["run", ".", "--resume"],
        ["run", "../../clean", "--task", "../../task.toml", "--runs", "link/../../../runs"],
        ["ping"],
    ],
)
def test_a_folder_that_cannot_be_looked_at_counts_as_one_with_a_job(
    ws: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], command: list[str]
) -> None:
    Job(ws).start([load_task(ws.parent / "task.toml")])
    (ws / "sub" / "a" / "b" / "c").mkdir(parents=True)
    (ws / "sub" / "link").symlink_to("a/b/c")
    if command == ["ping"]:
        (ws / "sub" / "harness.toml").touch()
    monkeypatch.chdir(ws / "sub")
    close(ws, monkeypatch)
    monkeypatch.setattr("harness.cli.role_model", lambda *_: pytest.fail("a model was made"))
    assert main(command) == 2
    assert ", where a job has run or which cannot be looked at" in capsys.readouterr().err


def test_a_workspace_keeps_its_own_job_when_its_name_cannot_be_followed(
    ws: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_model(monkeypatch, lambda: ScriptedModel([]))
    Job(ws).start([load_task(ws.parent / "task.toml")])
    monkeypatch.chdir(ws)
    assert main(["run", "missing/..", "--resume", "--runs", "../runs"]) == 0


@pytest.mark.parametrize(
    "command",
    [
        ["run", "missing/../alias", "--task", "task.toml"],
        ["run", "clean", "--task", "task.toml", "--runs", "missing/../alias"],
        ["lessons", "missing/../alias"],
        ["lessons", "--workspace", "missing/../alias"],
        ["run", "loop/../alias", "--task", "task.toml"],
        ["lessons", "--workspace", "loop/../alias"],
    ],
)
def test_a_link_into_a_job_is_seen_after_a_name_that_leads_nowhere(
    ws: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], command: list[str]
) -> None:
    Job(ws).start([load_task(ws.parent / "task.toml")])
    (ws.parent / "alias").symlink_to("ws/sub")
    (ws.parent / "loop").symlink_to("loop")
    monkeypatch.setattr("harness.cli.run_job", lambda *_, **__: pytest.fail("the job went on"))
    assert main(command) == 2
    assert f" {ws}, where a job has run" in capsys.readouterr().err


def test_run_takes_a_workspace_once_no_folder_above_has_job_state(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    use_model(monkeypatch, lambda: ScriptedModel([]))
    Job(ws).start([load_task(ws.parent / "task.toml")])
    command = ["run", "ws/sub", "--task", "task.toml"]
    assert main(command) == 2
    shutil.rmtree(ws / ".harness")
    assert main(command) == 0


@pytest.mark.parametrize("workspace", ["ws", "./ws/../ws", "ws/sub/..", "alias", "alias/sub/..", "ws/self"])
def test_a_workspace_keeps_its_own_job_under_every_name(
    ws: Path, monkeypatch: pytest.MonkeyPatch, workspace: str
) -> None:
    use_model(monkeypatch, lambda: ScriptedModel([]))
    (ws.parent / "alias").symlink_to("ws")
    (ws / "self").symlink_to(".")
    Job(ws).start([load_task(ws.parent / "task.toml")])
    assert main(["run", workspace, "--resume"]) == 0
    assert main(["run", workspace, "--task", "task.toml", "--start-over"]) == 0
    monkeypatch.chdir(ws / "sub")
    assert main(["run", "..", "--resume", "--runs", "../../runs"]) == 0


@pytest.mark.parametrize("option", ["--suite", "--configs"])
def test_eval_takes_no_tasks_or_configurations_from_the_folder_of_a_job(
    ws: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], option: str
) -> None:
    monkeypatch.setattr("harness.cli.run_eval", lambda *args, **kwargs: None)
    Job(ws).start([load_task(ws.parent / "task.toml")])
    assert main([*EVAL, option, str(ws / "practice")]) == 2
    assert f"is in {ws}, where a job has run" in capsys.readouterr().err


def test_nohup_keeps_the_harness_alive_when_the_terminal_closes() -> None:
    before = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        main([])
        assert signal.getsignal(signal.SIGHUP) is signal.SIG_IGN
    finally:
        signal.signal(signal.SIGHUP, before)


def test_a_folder_that_is_no_suite_is_an_error_message(ws: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["eval", "--suite", str(ws)]) == 2
    assert "is not a task suite" in capsys.readouterr().err
