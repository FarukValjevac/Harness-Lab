import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from conftest import without
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import PrivateAttr
from scripted import ScriptedModel, call, say

from harness.agent import RunResult
from harness.config import Config, HarnessConfig, ModelConfig, SandboxConfig
from harness.dispatch import dispatch
from harness.evals import EvalConfig, EvalStopped, Outcome, run_eval
from harness.grading import load_suite
from harness.models import chat_model
from harness.task import TaskSpec
from harness.tools.files import Workspace
from harness.tools.shell import LocalRunner
from harness.tools.shell import Outcome as Output
from harness.trace import read_trace

ROOT = Path(__file__).parent.parent
SUITE = load_suite(ROOT / "practice/easy")
SIX = [task.id for task in SUITE.tasks() if task.kind == "code"][:6]
GOALS = {task.id: task.goal for task in SUITE.tasks()}
BARE = EvalConfig("bare", HarnessConfig(parts=["Budget"], max_attempts=1))
CONFIG = Config(sandbox=SandboxConfig(kind="local"))
SOON = 10
"""Seconds until a thread that waits for another one gives up, and its test fails."""

Work = Callable[[str], None]


class QuickRunner:
    """Every command passes at once."""

    def run(self, argv: list[str], cwd: Path, timeout: float) -> Output:
        return Output(0, "1 passed")


def evaluate(out: Path, work: Work, workers: int = 3, tasks: list[str] = SIX, **kwargs: Any) -> list[Outcome]:
    """An eval whose sessions only call `work` with the id of their task."""

    def session(spec: TaskSpec, ws: Workspace, **_: Any) -> RunResult:
        work(spec.id)
        return RunResult("done", answer="done")

    kwargs = {"model": ScriptedModel([]), "runner": QuickRunner(), "session": session, **kwargs}
    return run_eval(SUITE, [BARE], CONFIG, out=out, tasks=tasks, workers=workers, **kwargs)


def saved(out: Path) -> list[str]:
    return [outcome["task"] for outcome in json.loads((out / "results.json").read_text())]


def test_six_tasks_on_three_workers_are_all_recorded(tmp_path: Path) -> None:
    three_at_once = threading.Barrier(3, timeout=SOON)
    outcomes = evaluate(tmp_path, lambda _: (three_at_once.wait(), None)[1])
    assert [o.task for o in outcomes] == saved(tmp_path) == SIX
    assert all(o.passed for o in outcomes)
    assert len({p.parent for p in tmp_path.glob("bare/*/trace.jsonl")}) == 6


def test_no_more_runs_at_once_than_workers(tmp_path: Path) -> None:
    lock, now, most = threading.Lock(), 0, 0
    pair = threading.Barrier(2, timeout=SOON)

    def work(_: str) -> None:
        nonlocal now, most
        with lock:
            now += 1
            most = max(most, now)
        pair.wait()
        with lock:
            now -= 1

    evaluate(tmp_path, work, workers=2)
    assert most == 2


def test_a_task_that_raises_does_not_stop_the_others(tmp_path: Path) -> None:
    def work(task: str) -> None:
        if task in (SIX[0], SIX[3]):
            raise RuntimeError("model went away")

    outcomes = evaluate(tmp_path, work)
    assert [o.task for o in outcomes] == SIX
    failed = {o.task: o.detail for o in outcomes if not o.passed}
    assert failed == dict.fromkeys((SIX[0], SIX[3]), "crash: RuntimeError: model went away")


def test_results_keep_the_order_of_the_runs_and_are_saved_after_each(tmp_path: Path) -> None:
    others_done = threading.Event()
    seen: list[tuple[str, list[str]]] = []

    def progress(outcome: Outcome) -> None:
        seen.append((outcome.task, saved(tmp_path)))
        if len(seen) == 2:
            others_done.set()

    tasks = SIX[:3]
    outcomes = evaluate(
        tmp_path,
        lambda task: assert_set(others_done) if task == tasks[0] else None,
        tasks=tasks,
        progress=progress,
    )
    assert seen[-1] == (tasks[0], tasks)  # it finished last, and is still the first
    assert [len(file) for _, file in seen] == [1, 2, 3]
    assert all(finished in file for finished, file in seen)
    assert [o.task for o in outcomes] == tasks


def assert_set(event: threading.Event) -> None:
    assert event.wait(SOON)


@pytest.mark.parametrize(
    "failure", [RunResult("rate_limited", reason="daily cap"), RunResult("unavailable", reason="bad key")]
)
def test_what_no_run_causes_stops_new_runs_and_keeps_those_at_work(tmp_path: Path, failure: RunResult) -> None:
    started: list[str] = []
    both, stopped = threading.Barrier(2, timeout=SOON), threading.Event()

    def session(spec: TaskSpec, ws: Workspace, **_: Any) -> RunResult:
        run = ws.root.parent.name
        started.append(run)
        if run == f"{SIX[0]}-1":
            both.wait()
            assert_set(stopped)
        if run == f"{SIX[0]}-2":
            both.wait()
            stopped.set()
            return failure
        return RunResult("done", answer="done")

    finished: list[Outcome] = []
    with pytest.raises(EvalStopped):
        evaluate(tmp_path, lambda _: None, 2, SIX[:1], repeat=30, session=session, outcomes=finished)
    # the other worker may take more runs until the failure is known, never all of them
    assert len(started) < 30
    assert len(finished) == len(started) - 1 and saved(tmp_path) == [SIX[0]] * len(finished)


def test_a_failure_of_the_work_stops_what_has_not_started() -> None:
    done: list[int] = []

    def work(item: int) -> None:
        if item == 0:
            raise OSError("disk full")
        done.append(item)

    with pytest.raises(OSError, match="disk full"):
        dispatch(range(200), work, 2, interrupt=lambda: None)
    assert len(done) < 199


def test_ctrl_c_in_a_terminal_does_not_reach_the_programs_of_a_worker() -> None:
    """Else a git command that it ends would count as a failure of the run."""
    blocked = "import signal; print(signal.SIGINT in signal.pthread_sigmask(signal.SIG_BLOCK, []))"
    seen: list[str] = []

    def work(_: int) -> None:
        seen.append(subprocess.run([sys.executable, "-c", blocked], capture_output=True, text=True).stdout.strip())

    dispatch(range(4), work, 2, interrupt=lambda: None)
    assert seen == ["True"] * 4
    assert signal.SIGINT not in signal.pthread_sigmask(signal.SIG_BLOCK, [])


def test_nothing_to_do_is_no_error() -> None:
    dispatch([], print, 3, interrupt=lambda: None)


def test_one_worker_runs_in_the_calling_thread_and_in_order(tmp_path: Path) -> None:
    seen: list[tuple[str, threading.Thread]] = []
    evaluate(tmp_path, lambda task: seen.append((task, threading.current_thread())), workers=1)
    assert seen == [(task, threading.current_thread()) for task in SIX]


def test_ctrl_c_with_one_worker_stops_the_run_where_it_is(tmp_path: Path) -> None:
    seen: list[str] = []

    def work(task: str) -> None:
        seen.append(f"{task} starts")
        if task == SIX[1]:
            signal.raise_signal(signal.SIGINT)
        seen.append(f"{task} ends")

    with pytest.raises(KeyboardInterrupt):
        evaluate(tmp_path, work, workers=1)
    assert seen == [f"{SIX[0]} starts", f"{SIX[0]} ends", f"{SIX[1]} starts"]
    assert saved(tmp_path) == SIX[:1]


class Reviewed(ScriptedModel):
    """Works on every task at the same time as another one: writes a file named after it, then says so."""

    _pace: threading.Barrier = PrivateAttr()

    def __init__(self, pace: threading.Barrier) -> None:
        super().__init__([])
        self._pace = pace

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        self._pace.wait()
        text = "\n".join(str(m.content) for m in messages)
        task = next(task for task in SIX if GOALS[task] in text)
        if "verdict" in text:
            reply = say(json.dumps({"verdict": "approve", "summary": task}))
        elif messages[-1].type == "tool":
            reply = say(f"wrote {task}")
        else:
            reply = call("write_file", path="new.py", content=f"# {task}\n")
        return ChatResult(generations=[ChatGeneration(message=reply)])


def test_what_the_parts_report_reaches_the_trace_of_their_own_run(tmp_path: Path) -> None:
    parts = without("CheckGate", "ContextReset")
    reviewed = Reviewed(threading.Barrier(2, timeout=SOON))
    outcomes = run_eval(
        SUITE,
        [EvalConfig("reviewed", HarnessConfig(parts=parts, max_attempts=1))],
        CONFIG,
        reviewed,
        tmp_path,
        SIX[:2],
        runner=QuickRunner(),
        workers=2,
    )
    assert [o.passed for o in outcomes] == [True, True]
    for task, other in (SIX[:2], SIX[1::-1]):
        trace = read_trace(tmp_path / "reviewed" / task / "trace.jsonl")
        events = [record["event"] for record in trace]
        assert events == ["run", "feature", "start", "model", "tool", "model", "review", "stop"]
        assert f"wrote {task}" in str(trace) and f"wrote {other}" not in str(trace)
        assert (tmp_path / "reviewed" / task / "workspace" / "new.py").read_text() == f"# {task}\n"


class Provider(ThreadingHTTPServer):
    """A model server that answers some tasks and leaves the others waiting."""

    daemon_threads = True

    def __init__(self, reply: Callable[[str], dict[str, Any] | None]) -> None:
        self.reply = reply
        self.waiting = threading.Semaphore(0)
        self.over = threading.Event()
        super().__init__(("127.0.0.1", 0), Handler)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_port}/v1"


class Handler(BaseHTTPRequestHandler):
    server: Provider

    def do_POST(self) -> None:
        message = self.server.reply(self.rfile.read(int(self.headers["content-length"])).decode())
        if message is None:
            self.server.waiting.release()
            self.server.over.wait()
            return
        body = json.dumps({"choices": [{"message": {"role": "assistant", **message}}]}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: Any) -> None:
        pass


@contextmanager
def provider(reply: Callable[[str], dict[str, Any] | None]) -> Iterator[Provider]:
    with Provider(reply) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            yield server
        finally:
            server.over.set()
            server.shutdown()
            thread.join()


def about(task: str, request: str) -> bool:
    return json.dumps(GOALS[task])[1:-1] in request


def run_command(command: str) -> dict[str, Any]:
    function = {"name": "run_command", "arguments": json.dumps({"command": command})}
    return {"content": None, "tool_calls": [{"id": "c1", "type": "function", "function": function}]}


def test_ctrl_c_ends_every_worker_and_keeps_the_finished_runs(tmp_path: Path) -> None:
    """One run has finished, two wait for a command and for the model, and two have not started."""
    one_done, sleeping = threading.Event(), tmp_path / "sleeping"
    program = f"import pathlib, time; pathlib.Path({str(sleeping)!r}).touch(); time.sleep(600)"

    def reply(request: str) -> dict[str, Any] | None:
        if about(SIX[0], request):
            return {"content": "done"}
        return run_command(f'python -c "{program}"') if about(SIX[1], request) else None

    def ctrl_c() -> None:
        ready = one_done.wait(SOON) and server.waiting.acquire(timeout=SOON)
        while ready and not sleeping.exists():
            time.sleep(0.01)
        os.kill(os.getpid(), signal.SIGINT)

    before = set(threading.enumerate())
    finished: list[Outcome] = []
    with provider(reply) as server:
        model = chat_model(ModelConfig(provider="openai-compatible", base_url=server.url), {})
        timer = threading.Thread(target=ctrl_c)
        timer.start()
        with pytest.raises(KeyboardInterrupt):
            run_eval(
                SUITE,
                [BARE],
                CONFIG,
                model,
                tmp_path / "out",
                SIX,
                runner=Graded(),
                progress=lambda _: one_done.set(),
                workers=3,
                outcomes=finished,
            )
        stopped = time.monotonic()
        timer.join()
    assert time.monotonic() - stopped < SOON
    assert set(threading.enumerate()) <= before
    assert [o.task for o in finished] == saved(tmp_path / "out") == SIX[:1]
    assert subprocess.run(["pgrep", "-f", str(sleeping)], capture_output=True).stdout == b""


class Graded(LocalRunner):
    """Runs the agent's commands, not the hidden tests."""

    def run(self, argv: list[str], cwd: Path, timeout: float) -> Output:
        return Output(0, "1 passed") if argv[0] == "pytest" else super().run(argv, cwd, timeout)


DOCKER = """#!/bin/sh
case "$1 $*" in
    run*" --no-header"*) ;;
    run*) echo "$4" >> "$CONTAINERS"; exec sleep 600 ;;
    rm*) echo "$3" >> "$REMOVED" ;;
esac
"""


@pytest.mark.parametrize("to_the_whole_group", [True, False], ids=["in a terminal", "with kill"])
def test_ctrl_c_on_the_command_line_leaves_no_container(tmp_path: Path, to_the_whole_group: bool) -> None:
    started, removed = tmp_path / "started", tmp_path / "removed"
    docker = tmp_path / "bin" / "docker"
    docker.parent.mkdir()
    docker.write_text(DOCKER)
    docker.chmod(0o755)

    def reply(request: str) -> dict[str, Any] | None:
        return {"content": "done"} if about(SIX[0], request) else run_command("python work.py")

    with provider(reply) as server:
        (tmp_path / "harness.toml").write_text(
            f'[models.worker]\nprovider = "openai-compatible"\nmodel = "m"\nbase_url = "{server.url}"\n'
        )
        command = ["eval", "--suite", str(ROOT / "practice/easy"), "--configs", str(ROOT / "evals.toml")]
        command += ["--only", "bare", "--tasks", ",".join(SIX), "--workers", "3"]
        env = {key: value for key, value in os.environ.items() if not key.startswith("HARNESS_")}
        env |= {"PATH": f"{docker.parent}:{env['PATH']}", "CONTAINERS": str(started), "REMOVED": str(removed)}
        with subprocess.Popen(
            [sys.executable, "-c", "import sys; from harness.cli import main; sys.exit(main())", *command],
            cwd=tmp_path,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            process_group=0,
        ) as process:
            try:
                deadline = time.monotonic() + 60
                while not started.exists() or len(started.read_text().splitlines()) < 3:
                    assert process.poll() is None and time.monotonic() < deadline
                    time.sleep(0.02)
                (os.killpg if to_the_whole_group else os.kill)(process.pid, signal.SIGINT)
                output, _ = process.communicate(timeout=SOON)
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)
    assert process.returncode == 0, output
    assert "stopped after 1 runs" in output and "Traceback" not in output
    assert sorted(removed.read_text().split()) == sorted(started.read_text().split())
    [results] = (tmp_path / "results").iterdir()
    assert "3 runs at once" in results.read_text() and f"| {SIX[0]} | ✓ |" in results.read_text()
