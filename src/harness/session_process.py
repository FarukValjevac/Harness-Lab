"""One agent session in a process of its own, which loads the code of a copy of the repository instead of this one's.

The changed code runs only there. This process keeps the trace, runs the commands and holds the limits itself, since it
cannot count on the copy to do so. What the other one sends is checked before anything uses it.
"""

import json
import math
import os
import queue
import select
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import asdict
from pathlib import Path
from typing import IO, Any

from pydantic import BaseModel, ConfigDict

import harness
from harness.agent import Emit, RunResult, Status, run_session
from harness.config import Config
from harness.cost import Spending
from harness.models import session_models
from harness.parts.budget import Budget
from harness.parts.tools import SandboxError
from harness.task import TaskSpec
from harness.tools.files import Workspace
from harness.tools.shell import STOP_CHECK_S, Outcome, StoppableRunner
from harness.trace import redact, secret_values

GRACE_S = 60.0
GRACE_CALLS = 5
"""How far a session may go over its limits before it is ended from here. `Budget` ends it at the limit itself."""
MAX_BYTES = 32_000_000
"""The most that one session may send."""
OWN_EVENTS = {"run", "feature", "crash", "judge"}
"""Only this process reports these."""
OWN_KEYS = {"time", "elapsed_s", "event", "seconds"}
"""What the trace adds to an event itself, and the time that only the improver's calls have."""


class SessionError(Exception):
    """What was wrong in the other process. It counts as a crash of the session."""


class Message(BaseModel):
    model_config = ConfigDict(strict=True)


class ToolEvent(Message):
    name: str
    arguments: dict[str, Any]
    ok: bool
    output: Any


class ModelEvent(Message):
    step: int
    content: str


SHAPES: dict[str, type[Message]] = {"tool": ToolEvent, "model": ModelEvent}
"""Of the events that others read from the trace."""


class Result(Message):
    status: Status
    answer: str
    steps: int
    reason: str
    last_feedback: str


class Child:
    """The messages from and to the other process, one JSON object per line. No wait outlasts a stop or the deadline."""

    def __init__(self, process: subprocess.Popen[bytes], stopped: threading.Event, deadline: float) -> None:
        assert process.stdin and process.stdout
        self.input, self.output = process.stdin.fileno(), process.stdout.fileno()
        self.stopped, self.deadline = stopped, deadline
        self.unread, self.received = b"", 0
        os.set_blocking(self.input, False)

    def left(self) -> float:
        return max(0.0, self.deadline - time.monotonic())

    def send(self, message: dict[str, Any]) -> None:
        data = json.dumps(message).encode() + b"\n"
        with suppress(BrokenPipeError):  # it has ended, and `receive` says so
            while data:
                self._wait([], [self.input])
                data = data[os.write(self.input, data[: select.PIPE_BUF]) :]

    def receive(self) -> dict[str, Any] | None:
        """None: the process ended."""
        while b"\n" not in self.unread:
            self._wait([self.output], [])
            new = os.read(self.output, 1 << 16)
            if not new:
                return None
            self.unread, self.received = self.unread + new, self.received + len(new)
            if self.received > MAX_BYTES:
                raise SessionError(f"the session sent more than {MAX_BYTES} bytes")
        line, self.unread = self.unread.split(b"\n", 1)
        try:
            message = json.loads(line, parse_constant=_no_number)
        except (ValueError, RecursionError) as exc:
            raise SessionError(f"the session sent something that is not JSON ({type(exc).__name__})") from exc
        return message if isinstance(message, dict) else {}

    def _wait(self, reading: list[int], writing: list[int]) -> None:
        while True:
            if self.stopped.is_set():
                raise KeyboardInterrupt
            if not self.left():
                raise TimeoutError
            if any(select.select(reading, writing, [], STOP_CHECK_S)):
                return


def _no_number(name: str) -> None:
    raise ValueError(f"{name} is not JSON")


def run_apart(
    copy: Path,
    env: Mapping[str, str],
    spec: TaskSpec,
    *,
    ws: Workspace,
    config: Config,
    runner: StoppableRunner,
    extra_context: str,
    emit: Emit,
    spending: Spending,
    **_: Any,
) -> RunResult:
    """`run_session` with the code in the copy, for `run_job`. `env` is all the environment that it gets.

    The other process makes its own models from the config, so those of this one are not used.
    """
    request = {
        "spec": spec.model_dump(include=set(TaskSpec.model_fields)),
        "workspace": str(ws.root.resolve()),
        "config": config.model_dump(),
        "context": extra_context,
        "dollars": spending.dollars,
    }
    deadline = time.monotonic() + config.harness.max_minutes * 60 + GRACE_S
    command = [sys.executable, "-P", "-m", "harness.session_process"]
    with runner.at_work() as stopped, tempfile.TemporaryFile() as errors:
        pipes: dict[str, Any] = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE, "stderr": errors, "bufsize": 0}
        with subprocess.Popen(command, cwd=copy, env=env, process_group=0, **pipes) as process:
            try:
                child = Child(process, stopped, deadline)
                child.send(request)
                hello = child.receive()
                if not hello or not Path(str(hello.get("harness"))).is_relative_to(copy.resolve()):
                    # not the agent's fault: every run would fail
                    raise SandboxError(f"the changed code in {copy} was not loaded: {hello or _end_of(errors)}")
                return follow(child, ws, config, runner, emit, spending, lambda: _end_of(errors))
            except TimeoutError:
                return RunResult("timeout", reason=f"ended {GRACE_S:.0f}s after its time limit")
            finally:
                with suppress(ProcessLookupError, PermissionError):  # it has just ended; macOS says the second
                    os.killpg(process.pid, signal.SIGKILL)


def follow(
    child: Child,
    ws: Workspace,
    config: Config,
    runner: StoppableRunner,
    emit: Emit,
    spending: Spending,
    problem: Callable[[], str],
) -> RunResult:
    """Does what the session asks for until it ends, or until it is too far over a limit."""
    limits = config.harness
    budget = Budget(max_dollars=limits.max_dollars, spent=lambda: spending.dollars)
    steps = unpaid = 0
    while (message := child.receive()) is not None:
        match message:
            case {"event": str(event), "data": dict(data)}:
                data = checked(event, data)
                if call := data.get("call"):
                    unpaid += budget.out_of_dollars() is not None
                    spending.add(call["cost"])
                steps += event == "model"
                emit(event, data)
                if steps > limits.max_steps + GRACE_CALLS:
                    return RunResult("max_steps", steps=steps, reason=f"went on after {limits.max_steps} steps")
                if unpaid > GRACE_CALLS:
                    return RunResult("max_dollars", steps=steps, reason=f"went on after {budget.out_of_dollars()}")
            case {"run": [str(), *_] as argv, "timeout": int() | float() as timeout}:
                child.send(asdict(runner.run([str(arg) for arg in argv], ws.root, min(timeout, child.left()))))
            case {"result": dict(result)}:
                return RunResult(**Result.model_validate(result).model_dump())
            case {"crash": str(error), "traceback": str(details)}:
                crash = SessionError(error)
                crash.add_note(details)
                raise crash
            case _:
                raise SessionError("the session sent a message of an unknown form")
    raise SessionError(f"the session's process ended without a result: {problem()}")


def checked(event: str, data: dict[str, Any]) -> dict[str, Any]:
    """The event as the trace may hold it: later the scores and the round's spending are read from there."""
    if event in OWN_EVENTS or OWN_KEYS & data.keys():
        raise SessionError(f"the session may not report {event!r} with {', '.join(data)}")
    if event in SHAPES:
        SHAPES[event].model_validate(data)
    if event == "model" or data.get("call") is not None:
        return {**data, "call": checked_call(data.get("call"))}
    return data


def checked_call(call: Any) -> dict[str, Any]:
    """What a call used and cost. A number that cannot be right counts as not known, never as nothing."""
    found = call if isinstance(call, dict) else {}

    def number(name: str, *kinds: type) -> Any:
        value: Any = found.get(name)
        return value if type(value) in kinds and math.isfinite(value) and value >= 0 else None

    prompt, completion = number("prompt_tokens", int), number("completion_tokens", int)
    if prompt is None or completion is None:
        prompt = completion = None
    cost = number("cost", int, float)
    return {"model": str(found.get("model")), "prompt_tokens": prompt, "completion_tokens": completion, "cost": cost}


def _end_of(errors: IO[bytes]) -> str:
    size = errors.seek(0, os.SEEK_END)
    errors.seek(max(0, size - 2000))
    return str(redact(errors.read().decode(errors="replace").strip(), secret_values())) or "no error message"


class ParentRunner:
    """Asks the first process to run a command in the session's workspace. That one also ends it on a stop."""

    def __init__(self, send: Callable[[dict[str, Any]], None], answers: "queue.Queue[dict[str, Any]]") -> None:
        self.send, self.answers = send, answers

    def run(self, argv: list[str], cwd: Path, timeout: float) -> Outcome:
        self.send({"run": argv, "timeout": timeout})
        return Outcome(**self.answers.get())


def main() -> None:
    """The other side: the session itself, in the process with the changed code."""
    source, target = os.fdopen(os.dup(0), "rb"), os.fdopen(os.dup(1), "wb")
    with open(os.devnull) as nothing:  # neither a `print` nor a program started here gets at the messages
        os.dup2(nothing.fileno(), 0)
    os.dup2(2, 1)

    def send(message: dict[str, Any]) -> None:
        target.write(json.dumps(message).encode() + b"\n")
        target.flush()

    answers: queue.Queue[dict[str, Any]] = queue.Queue()

    def listen() -> None:
        for line in source:
            answers.put(json.loads(line))
        os._exit(1)  # the process that wants the result is gone

    threading.Thread(target=listen, daemon=True).start()
    send({"harness": str(Path(harness.__file__).resolve())})
    request = answers.get()
    config = Config.model_validate(request["config"])
    try:
        model, reviewer, screener = session_models(config, config.harness.parts)
        result = run_session(
            TaskSpec.model_validate(request["spec"]),
            Workspace(Path(request["workspace"])),
            config,
            model,
            reviewer=reviewer,
            screener=screener,
            runner=ParentRunner(send, answers),
            extra_context=request["context"],
            emit=lambda event, data: send({"event": event, "data": data}),
            spending=Spending(config.prices, request["dollars"]),
        )
    except Exception as exc:
        send({"crash": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc()})
    else:
        send({"result": {name: getattr(result, name) for name in Result.model_fields}})


if __name__ == "__main__":
    main()
