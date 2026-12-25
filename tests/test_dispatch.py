import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from conftest import without
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import PrivateAttr
from scripted import ScriptedModel, call, say

from harness.agent import RunResult
from harness.config import Config, HarnessConfig, ModelConfig, SandboxConfig
from harness.dispatch import dispatch
from harness.evals import EvalConfig, EvalStopped, run_eval
from harness.grading import load_suite
from harness.models import chat_model
from harness.repo import git
from harness.results import Outcome
from harness.task import TaskSpec
from harness.tools.files import Workspace
from harness.tools.shell import LocalRunner, StoppableRunner
from harness.tools.shell import Outcome as Output
from harness.trace import read_trace, run_meta

ROOT = Path(__file__).parent.parent
SUITE = load_suite(ROOT / "practice/easy")
SIX = [task.id for task in SUITE.tasks() if task.kind == "code"][:6]
GOALS = {task.id: task.goal for task in SUITE.tasks()}
BARE = EvalConfig("bare", HarnessConfig(parts=["Budget"], max_attempts=1))
CONFIG = Config(sandbox=SandboxConfig(kind="local"))
META = run_meta(CONFIG, "v001")
SOON = 10
"""Seconds until a thread that waits for another one gives up, and its test fails."""

Work = Callable[[str], None]


class QuickRunner(StoppableRunner):
    """Every command passes at once."""

    def _run(self, argv: list[str], cwd: Path, timeout: float) -> Output:
        return Output(0, "1 passed")


def evaluate(out: Path, work: Work, workers: int = 3, tasks: list[str] = SIX, **kwargs: Any) -> list[Outcome]:
    """An eval whose sessions only call `work` with the id of their task."""

    def session(spec: TaskSpec, ws: Workspace, **_: Any) -> RunResult:
        work(spec.id)
        return RunResult("done", answer="done")

    kwargs = {"model": ScriptedModel([]), "runner": QuickRunner(), "session": session, "meta": META, **kwargs}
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


def test_ctrl_c_in_a_terminal_does_not_reach_the_git_commands_of_a_worker(tmp_path: Path) -> None:
    """Else one that it ends would count as a failure of the run."""
    alias = f"alias.group=!'{sys.executable}' -c 'import os; print(os.getpgrp())'"
    seen: list[int] = []

    def work(_: int) -> None:
        seen.append(int(git(tmp_path, "-c", alias, "group").stdout))

    git(tmp_path, "init", "-q")
    dispatch(range(4), work, 2, interrupt=lambda: None)
    assert len(seen) == 4 and os.getpgrp() not in seen


def test_ctrl_c_while_the_workers_start_stops_them(monkeypatch: pytest.MonkeyPatch) -> None:
    start, interrupted, done = threading.Thread.start, threading.Event(), []

    def start_and_ctrl_c(thread: threading.Thread) -> None:
        monkeypatch.undo()
        start(thread)
        signal.raise_signal(signal.SIGINT)

    def work(item: int) -> None:
        assert_set(interrupted)
        done.append(item)

    monkeypatch.setattr(threading.Thread, "start", start_and_ctrl_c)
    with pytest.raises(KeyboardInterrupt):
        dispatch(range(200), work, 2, interrupted.set)
    assert interrupted.is_set() and len(done) <= 2


def test_a_signal_that_another_thread_gets_stops_the_workers_at_once() -> None:
    interrupted, in_time = threading.Event(), []

    def work(_: int) -> None:
        signal.pthread_kill(threading.get_ident(), signal.SIGINT)
        in_time.append(interrupted.wait(SOON))

    with pytest.raises(KeyboardInterrupt):
        dispatch([0], work, 2, interrupted.set)
    assert interrupted.is_set() and False not in in_time


def test_a_stopped_runner_starts_no_command(tmp_path: Path) -> None:
    runner = LocalRunner()
    runner.interrupt()
    with pytest.raises(KeyboardInterrupt):
        runner.run([sys.executable, "-c", "open('started', 'w')"], tmp_path, 10)
    assert not (tmp_path / "started").exists()


def test_threads_share_one_rate_limit() -> None:
    limiter = chat_model(ModelConfig(requests_per_minute=0.01), {}).rate_limiter
    assert limiter is not None
    got: list[bool] = []
    dispatch(range(8), lambda _: got.append(limiter.acquire(blocking=False)), 8, interrupt=lambda: None)
    assert got.count(True) == 1


def test_each_run_has_its_own_models_with_the_rate_limit_of_all(tmp_path: Path) -> None:
    """LangChain changes a model on its first call, which fails while another thread uses the same one."""
    names = ("model", "reviewer", "screener")
    models: dict[str, Any] = {name: chat_model(ModelConfig(requests_per_minute=1), {}) for name in names}
    seen: dict[str, list[BaseChatModel]] = {name: [] for name in names}

    def session(spec: TaskSpec, ws: Workspace, **options: Any) -> RunResult:
        for name in names:
            seen[name].append(options[name])
        return RunResult("done", answer="done")

    evaluate(tmp_path, lambda _: None, session=session, **models)
    for name, model in models.items():
        assert len({id(own) for own in (model, *seen[name])}) == len(SIX) + 1
        assert model.rate_limiter and all(own.rate_limiter is model.rate_limiter for own in seen[name])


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
        meta=META,
    )
    assert [o.passed for o in outcomes] == [True, True]
    for task, other in (SIX[:2], SIX[1::-1]):
        trace = read_trace(tmp_path / "reviewed" / task / "trace.jsonl")
        events = [record["event"] for record in trace]
        assert events == ["run", "feature", "start", "model", "tool", "model", "review", "stop"]
        assert f"wrote {task}" in str(trace) and f"wrote {other}" not in str(trace)
        assert (tmp_path / "reviewed" / task / "workspace" / "new.py").read_text() == f"# {task}\n"


class Provider(ThreadingHTTPServer):
    """A model server that answers some tasks at once and the others when it is over."""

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
            message = {"content": "done"}
        body = json.dumps({"choices": [{"message": {"role": "assistant", **message}}]}).encode()
        with suppress(ConnectionError):  # whoever asked may have ended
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


def test_ctrl_c_ends_the_commands_and_records_nothing_after_it(tmp_path: Path) -> None:
    """One run has finished, one waits for a command, two for the model, and two have not started."""
    one_done, sleeping = threading.Event(), tmp_path / "sleeping"
    program = f"import pathlib, time; pathlib.Path({str(sleeping)!r}).touch(); time.sleep(600)"

    def reply(request: str) -> dict[str, Any] | None:
        if about(SIX[0], request):
            return {"content": "done"}
        return run_command(f'python -c "{program}"') if about(SIX[1], request) else None

    def ctrl_c() -> None:
        ready = one_done.wait(SOON) and all(server.waiting.acquire(timeout=SOON) for _ in range(2))
        while ready and not sleeping.exists():
            time.sleep(0.01)
        os.kill(os.getpid(), signal.SIGINT)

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
                meta=META,
            )
        assert subprocess.run(["pgrep", "-f", str(sleeping)], capture_output=True).stdout == b""
        assert not server.over.is_set()  # it did not wait for the model
        timer.join()
        server.over.set()  # now the model answers, and the run that waited for it goes on to its end
        for thread in threading.enumerate():
            if thread.name.startswith("ThreadPoolExecutor"):
                thread.join(SOON)
                assert not thread.is_alive()
    assert [o.task for o in finished] == saved(tmp_path / "out") == SIX[:1]
    assert {folder.name for folder in (tmp_path / "out" / "bare").iterdir()} == set(SIX[:4])


class Graded(LocalRunner):
    """Runs the agent's commands, not the hidden tests."""

    def run(self, argv: list[str], cwd: Path, timeout: float) -> Output:
        return Output(0, "1 passed") if argv[0] == "pytest" else super().run(argv, cwd, timeout)


DOCKER = """#!/bin/sh
case "$1 $*" in
    run*" --no-header"*) ;;
    run*) echo "$4" >> "$CONTAINERS"; exec sleep 600 ;;
    rm*) touch "$REMOVED"; sleep 0.3; echo "$3" >> "$REMOVED" ;;
esac
"""


def wait_until(ready: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 60
    while not ready():
        assert time.monotonic() < deadline
        time.sleep(0.02)


@contextmanager
def command_line(folder: Path, server: Provider, workers: int, **env: str) -> Iterator[subprocess.Popen[str]]:
    """`harness eval` of six tasks, in a process group of its own as in a terminal."""
    with (folder / "harness.toml").open("a") as settings:
        settings.write(f'[models.worker]\nprovider = "openai-compatible"\nmodel = "m"\nbase_url = "{server.url}"\n')
    command = ["eval", "--suite", str(ROOT / "practice/easy"), "--configs", str(ROOT / "evals.toml")]
    command += ["--only", "bare", "--tasks", ",".join(SIX), "--workers", str(workers)]
    with subprocess.Popen(
        [sys.executable, "-c", "import sys; from harness.cli import main; sys.exit(main())", *command],
        cwd=folder,
        env={key: value for key, value in os.environ.items() if not key.startswith("HARNESS_")} | env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        process_group=0,
    ) as process:
        try:
            yield process
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)


@pytest.mark.parametrize("workers", [1, 3])
@pytest.mark.parametrize("to_the_whole_group", [True, False], ids=["in a terminal", "with kill"])
def test_ctrl_c_twice_on_the_command_line_leaves_no_container(
    tmp_path: Path, to_the_whole_group: bool, workers: int
) -> None:
    """With three workers, two have a container and the third waits for the model."""
    started, removed = tmp_path / "started", tmp_path / "removed"
    docker = tmp_path / "bin" / "docker"
    docker.parent.mkdir()
    docker.write_text(DOCKER)
    docker.chmod(0o755)

    def reply(request: str) -> dict[str, Any] | None:
        if about(SIX[0], request):
            return {"content": "done"}
        return None if about(SIX[2], request) else run_command("python work.py")

    containers = min(workers, 2)
    env = {"PATH": f"{docker.parent}:{os.environ['PATH']}", "CONTAINERS": str(started), "REMOVED": str(removed)}
    stop = os.killpg if to_the_whole_group else os.kill
    with provider(reply) as server, command_line(tmp_path, server, workers, **env) as process:
        wait_until(lambda: started.exists() and len(started.read_text().split()) == containers)
        assert workers == 1 or server.waiting.acquire(timeout=SOON)
        stop(process.pid, signal.SIGINT)
        wait_until(removed.exists)
        stop(process.pid, signal.SIGINT)
        output, _ = process.communicate(timeout=SOON)
    assert process.returncode == 0, output
    assert "stopped after 1 runs" in output and "Traceback" not in output
    wait_until(lambda: sorted(removed.read_text().split()) == sorted(started.read_text().split()))
    [results] = (tmp_path / "results").iterdir()
    assert ("3 runs at once" in results.read_text()) == (workers == 3)
    assert f"| {SIX[0]} | ✓ |" in results.read_text()


@pytest.mark.parametrize(
    ("workers", "stops"),
    [
        (1, [signal.SIGTERM]),
        (1, [signal.SIGHUP]),
        (3, [signal.SIGTERM]),
        (3, [signal.SIGHUP]),
        (3, [signal.SIGINT, signal.SIGTERM]),
    ],
)
def test_the_end_of_the_harness_ends_its_local_commands(
    tmp_path: Path, workers: int, stops: list[signal.Signals]
) -> None:
    """Also when nobody reads what it prints any more, as after a closed terminal."""
    (tmp_path / "harness.toml").write_text('[sandbox]\nkind = "local"\n')
    sleeping = tmp_path / "sleeping"
    program = f"import pathlib, time; pathlib.Path({str(sleeping)!r}).touch(); time.sleep(600)"

    def reply(request: str) -> dict[str, Any] | None:
        return {"content": "done"} if about(SIX[0], request) else run_command(f'python -c "{program}"')

    with provider(reply) as server, command_line(tmp_path, server, workers) as process:
        assert process.stdout is not None
        wait_until(lambda: sleeping.exists() and SIX[0] in "".join(map(Path.read_text, tmp_path.rglob("results.json"))))
        process.stdout.close()
        for number in (signal.SIGSTOP, *stops, signal.SIGCONT):  # a stopped process gets the others at once
            process.send_signal(number)
        process.wait(SOON)
    assert subprocess.run(["pgrep", "-f", str(sleeping)], capture_output=True).stdout == b""
    [results] = (tmp_path / "results").iterdir()
    assert f"| {SIX[0]} |" in results.read_text()
