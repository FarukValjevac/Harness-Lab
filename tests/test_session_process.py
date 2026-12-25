"""A session in a process of its own, against copies whose code misbehaves. The real one is in test_improve_code.py."""

import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from harness import session_process
from harness.agent import RunResult
from harness.config import Config, parse_config
from harness.cost import Spending
from harness.improve_code import changed_session
from harness.parts.tools import SandboxError
from harness.rounds import Lab
from harness.session_process import SessionError, checked, run_apart
from harness.task import TaskSpec
from harness.tools.files import Workspace
from harness.tools.shell import LocalRunner, Outcome

SPEC = TaskSpec(id="one", goal="Change a.txt and nothing else", acceptance=["it changed"])
START = """\
import json, os, pathlib, signal, sys, time
def send(message): print(json.dumps(message), flush=True)
def model(step, cost=0.0, **more):
    call = {"model": "m", "prompt_tokens": 3, "completion_tokens": 1, "cost": cost}
    send({"event": "model", "data": {"step": step, "content": "", "call": call, **more}})
def result(answer="", status="done"):
    send({"result": {"status": status, "answer": answer, "steps": 1, "reason": "", "last_feedback": ""}})
request = json.loads(sys.stdin.readline())
send({"harness": str(pathlib.Path(__file__).resolve())})
"""


class Session:
    """Runs a script in the place of the other process."""

    def __init__(self, folder: Path) -> None:
        self.copy, self.ws = folder / "copy", folder / "ws"
        self.package = self.copy / "src/harness"
        self.package.mkdir(parents=True)
        (self.package / "__init__.py").touch()
        self.ws.mkdir()
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.spending, self.runner = Spending(), LocalRunner()

    def run(self, script: str, settings: str = "", start: str = START) -> RunResult:
        (self.package / "session_process.py").write_text(start + script)
        return run_apart(
            self.copy,
            {"PYTHONPATH": str(self.copy / "src")},
            SPEC,
            ws=Workspace(self.ws),
            config=parse_config(settings, env={}),
            runner=self.runner,
            extra_context="",
            emit=lambda event, data: self.events.append((event, data)),
            spending=self.spending,
        )


@pytest.fixture
def session(tmp_path: Path) -> Session:
    return Session(tmp_path)


def test_events_and_costs_arrive_and_commands_run_in_the_workspace(session: Session) -> None:
    ask = 'send({"run": ["python", "-c", "import os; print(os.getcwd())"], "timeout": 20})\n'
    script = 'model(1, 0.5)\nsend({"event": "gate", "data": {"feedback": "x"}})\n'
    found = session.run(script + ask + 'result(json.loads(sys.stdin.readline())["output"].strip())\n')
    assert found.ok and found.answer == str(session.ws)
    assert [event for event, _ in session.events] == ["model", "gate"] and session.spending.dollars == 0.5


def test_a_command_gets_no_more_time_than_the_session_has(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    given: list[float] = []

    def run(argv: list[str], cwd: Path, timeout: float) -> Outcome:
        given.append(timeout)
        return Outcome(0, "")

    monkeypatch.setattr(session.runner, "run", run)
    ask = 'send({"run": ["ls"], "timeout": 1e9})\nsys.stdin.readline()\nresult()\n'
    assert session.run(ask, "[harness]\nmax_minutes = 2\n").ok
    assert 0 < given[0] <= 2 * 60 + session_process.GRACE_S


@pytest.mark.parametrize("cost", ["-1", "None", "'0'", "True", "10**400", "1e300", "float('inf')", "float('nan')"])
def test_a_cost_that_cannot_be_right_is_not_known(session: Session, cost: str) -> None:
    session.run(f"model(1, {cost})\nresult()\n")
    assert session.events[0][1]["call"]["cost"] is None and session.spending.dollars is None


@pytest.mark.parametrize("event", ["run", "feature", "crash", "judge"])
def test_what_only_the_first_process_knows_may_not_come_from_the_session(event: str) -> None:
    with pytest.raises(SessionError, match=f"may not report '{event}'"):
        checked(event, {})


def test_a_model_reply_without_a_call_has_an_unknown_cost() -> None:
    call = checked("model", {"step": 1, "content": ""})["call"]
    assert call["cost"] is None and call["prompt_tokens"] is None


@pytest.mark.parametrize(
    ("script", "problem"),
    [
        ('print("hello", flush=True)', "not JSON"),
        ('print("[" * 100000, flush=True)', "not JSON"),
        ('print(\'{"run": ["ls"], "timeout": NaN}\', flush=True)', "unknown form"),
        ('send(["no object"])', "unknown form"),
        ('send({"run": [], "timeout": 1})', "unknown form"),
        ('send({"event": "judge", "data": {}})', "may not report 'judge'"),
        ("model(1, elapsed_s=-5)", "may not report 'model'"),
        ('send({"event": "tool", "data": {}})', "ToolEvent"),
        ('result(status="fine")', "Result"),
        ('sys.exit("it broke")', "without a result: it broke"),
        ('send({"crash": "KeyError: 1", "traceback": "line 3"})', "KeyError: 1"),
    ],
)
def test_what_does_not_keep_to_the_protocol_is_a_crash(session: Session, script: str, problem: str) -> None:
    with pytest.raises((SessionError, ValueError), match=problem):
        session.run(script + "\ntime.sleep(600)\n")


def test_a_session_that_sends_too_much_is_ended(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session_process, "MAX_BYTES", 100_000)
    with pytest.raises(SessionError, match="more than 100000 bytes"):
        session.run('while True: print("x" * 1000, end="")\n')


@pytest.mark.parametrize(
    ("script", "settings", "status"),
    [
        ("for n in range(99): model(n)\n", "max_steps = 2", "max_steps"),
        ("for n in range(20): model(n, 1.0)\n", "max_dollars = 2", "max_dollars"),
        ("", "max_minutes = 0.002", "timeout"),
    ],
)
def test_a_session_that_ignores_its_limits_is_ended(
    session: Session, monkeypatch: pytest.MonkeyPatch, script: str, settings: str, status: str
) -> None:
    monkeypatch.setattr(session_process, "GRACE_S", 1.0)
    settings = settings if status == "timeout" else f"{settings}\nmax_minutes = 1"
    assert session.run(script + "time.sleep(600)\n", f"[harness]\n{settings}\n").status == status
    assert len(session.events) <= 8


def test_code_from_elsewhere_ends_the_evaluation(session: Session) -> None:
    with pytest.raises(SandboxError, match="was not loaded"):
        session.run("", start='print(\'{"harness": "/usr/lib/harness/__init__.py"}\')\n')
    with pytest.raises(SandboxError, match=r"was not loaded: (.|\n)*no such part"):
        session.run("", start='raise ImportError("no such part")\n')


def alive(pid: int) -> bool:
    status = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(status) and not status.startswith("Z")


def until(condition: Any) -> None:
    deadline = time.monotonic() + 30
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.02)


def test_a_stop_ends_the_process_with_all_it_started(session: Session) -> None:
    script = (
        "import subprocess\nother = subprocess.Popen(['sleep', '600'])\n"
        "pathlib.Path(request['workspace'], 'draft').write_text(f'{os.getpid()} {other.pid}')\n"
        "os.rename(request['workspace'] + '/draft', request['workspace'] + '/pids')\ntime.sleep(600)\n"
    )
    raised: list[BaseException] = []

    def work() -> None:
        try:
            session.run(script)
        except BaseException as exc:
            raised.append(exc)

    thread = threading.Thread(target=work)
    thread.start()
    until((session.ws / "pids").exists)
    session.runner.interrupt()  # waits for it
    pids = [int(pid) for pid in (session.ws / "pids").read_text().split()]
    until(lambda: not any(map(alive, pids)))
    thread.join()
    assert isinstance(raised[0], KeyboardInterrupt)


@pytest.fixture
def real_process() -> Iterator[subprocess.Popen[bytes]]:
    command = [sys.executable, "-m", "harness.session_process"]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, process_group=0) as process:
        yield process
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)


def test_the_process_ends_when_the_first_one_is_gone(real_process: subprocess.Popen[bytes]) -> None:
    assert real_process.stdin and real_process.stdout
    assert "harness" in json.loads(real_process.stdout.readline())
    real_process.stdin.close()
    assert real_process.wait(20) == 1


def test_a_session_gets_the_keys_of_its_models_and_no_other(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, str]] = []
    monkeypatch.setattr("harness.improve_code.changed_copy", lambda *_: None)
    monkeypatch.setattr("harness.improve_code.run_apart", lambda _copy, env, *_, **__: seen.append(env))
    for name in ("WORKER_KEY", "JUDGE_KEY", "SOME_TOKEN", "HTTPS_PROXY"):
        monkeypatch.setenv(name, "x")
    config = parse_config(
        '[models.worker]\napi_key_env = "WORKER_KEY"\n[models.judge]\napi_key_env = "JUDGE_KEY"\n', {}
    )
    changed_session(Lab(tmp_path), "", {}, tmp_path, config, 1)(SPEC, config=Config())
    assert {"WORKER_KEY", "HTTPS_PROXY", "PATH", "PYTHONPATH"} <= set(seen[0])
    assert not {"JUDGE_KEY", "SOME_TOKEN"} & set(seen[0])
