"""Run commands for the agent: only allowlisted programs, inside a container without network."""

import itertools
import os
import shlex
import signal
import subprocess
import threading
import time
import uuid
from abc import ABC, abstractmethod
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any, Protocol

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from harness.config import SandboxConfig
from harness.parts.tools import MAX_OUTPUT_CHARS, SandboxError, ToolError, make_tool
from harness.tools.files import PROTECTED, Workspace

SANDBOX_DOCKERFILE = """\
FROM python:3.12-slim
RUN pip install --no-cache-dir pytest ruff mypy hypothesis
ENV PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS="-p no:cacheprovider"
WORKDIR /workspace
"""


@dataclass(frozen=True)
class Outcome:
    exit_code: int
    output: str
    timed_out: bool = False


class Runner(Protocol):
    def run(self, argv: list[str], cwd: Path, timeout: float) -> Outcome: ...


STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
"""Ctrl-C, `kill` or `timeout`, and a closed terminal."""


@contextmanager
def stopped_once() -> Iterator[None]:
    """The first stop signal raises `KeyboardInterrupt`; more of them are ignored, so nothing disturbs the cleanup.

    For the main thread, and only while it waits for others: Python may lose the one exception in other code.
    """
    stopped = False

    def stop(*_: object) -> None:
        nonlocal stopped
        if not stopped:  # with SIG_IGN here, Python would print an error for a signal that arrives at the same time
            stopped = True
            raise KeyboardInterrupt

    handlers = {number: signal.getsignal(number) for number in STOP_SIGNALS}
    try:
        for number, handler in handlers.items():
            if handler is not signal.SIG_IGN:  # `nohup` ignores one
                signal.signal(number, stop)
        yield
    finally:
        for number, handler in handlers.items():
            signal.signal(number, handler)


def _completed(proc: subprocess.CompletedProcess[str]) -> Outcome:
    return Outcome(proc.returncode, proc.stdout + proc.stderr)


STOP_CHECK_S = 0.1


def run_program(
    argv: list[str], stopped: threading.Event, timeout: float = float("inf"), input: str | None = None, **options: Any
) -> subprocess.CompletedProcess[str]:
    """`subprocess.run` that ends the program with all it has started: on a stop, which another thread tells it of with
    `stopped`, and after the timeout."""
    if stopped.is_set():
        raise KeyboardInterrupt
    pipes: dict[str, Any] = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
    if input is not None:
        pipes["stdin"] = subprocess.PIPE
    deadline = time.monotonic() + timeout
    with subprocess.Popen(argv, text=True, process_group=0, **pipes, **options) as process:
        try:
            while True:
                try:
                    out, err = process.communicate(input, min(STOP_CHECK_S, max(0.0, deadline - time.monotonic())))
                    return subprocess.CompletedProcess(argv, process.returncode, out, err)
                except subprocess.TimeoutExpired:
                    input = None  # the first call keeps what is left to send
                    if stopped.is_set():
                        raise KeyboardInterrupt from None
                    if time.monotonic() >= deadline:
                        raise
        except BaseException:
            with suppress(ProcessLookupError, PermissionError):  # it has just ended; macOS says the second
                os.killpg(process.pid, signal.SIGKILL)
            raise


class StoppableRunner(ABC):
    """A runner whose commands another thread can end."""

    def __init__(self) -> None:
        self._stopped = threading.Event()
        self._at_work = 0
        self._changed = threading.Condition()

    def run(self, argv: list[str], cwd: Path, timeout: float) -> Outcome:
        with self.at_work() as stopped:
            if stopped.is_set():  # or a container that never starts would be removed, which takes seconds
                raise KeyboardInterrupt
            return self._run(argv, cwd, timeout)

    @contextmanager
    def at_work(self) -> Iterator[threading.Event]:
        """Around whatever `interrupt` has to wait for, which has to end soon after the event is set."""
        with self._changed:
            self._at_work += 1
        try:
            yield self._stopped
        finally:
            with self._changed:
                self._at_work -= 1
                self._changed.notify_all()

    @abstractmethod
    def _run(self, argv: list[str], cwd: Path, timeout: float) -> Outcome: ...

    def interrupt(self) -> None:
        """Ends the commands of other threads, now and later, and waits until none is left."""
        self._stopped.set()
        with self._changed:
            self._changed.wait_for(lambda: self._at_work == 0)


class LocalRunner(StoppableRunner):
    """No isolation at all. For tests and for machines without Docker, on explicit opt-in."""

    def __init__(self, env: dict[str, str] | None = None) -> None:
        super().__init__()
        self.env = env
        """All the environment that a command gets. None: that of the harness."""

    def _run(self, argv: list[str], cwd: Path, timeout: float) -> Outcome:
        try:
            return _completed(run_program(argv, self._stopped, timeout, cwd=cwd, env=self.env))
        except subprocess.TimeoutExpired:
            return Outcome(-1, "", timed_out=True)
        except FileNotFoundError:
            return Outcome(127, f"{argv[0]}: command not found")


SAME_LETTER = {"s": "sS\u017f", "\u00df": "\u00df\u1e9e"}
"""Long s and sharp s: letters that `casefold` treats as s and ss, beyond upper and lower case."""


def spellings(name: str) -> list[str]:
    """Every form of a name that `Workspace.resolve` treats as the name; a disk may take them for the same folder."""
    forms = (name, name.replace("ss", "\u00df"))
    letters = [[SAME_LETTER.get(c, c + c.upper()) for c in form] for form in forms]
    return sorted({"".join(chosen) for options in letters for chosen in itertools.product(*options)})


def read_only_mounts(root: Path) -> list[str]:
    """Docker options that keep git metadata and job state read-only inside the writable workspace."""
    options = []
    for name in sorted(PROTECTED):
        folder = root / name
        if folder.is_symlink():
            raise SandboxError(f"'{name}' is a symbolic link, so the sandbox cannot keep it read-only")
        if not folder.exists():
            folder.mkdir()  # a mount needs it; Docker would create it as root
        for spelling in spellings(name):
            if os.path.exists(root / spelling) and (root / spelling).samefile(folder):
                options += ["-v", f"{folder}:/workspace/{spelling}:ro"]
    return options


REMOVE = """\
for _ in 1 2 3 4 5 6 7 8 9 10; do
    docker rm --force "$0" 2>&1 | grep -q "No such container" || exit 0
    sleep 0.5
done"""
"""Docker may still be creating the container when the command that asked for it has ended."""
REMOVAL_WAIT_S = 10


def remove_container(name: str) -> None:
    """Whatever ends the wait, a second Ctrl-C or a Docker that does not answer, the removal goes on by itself."""
    command = ["sh", "-c", REMOVE, name]
    removal = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, process_group=0)
    with suppress(subprocess.TimeoutExpired):
        removal.wait(REMOVAL_WAIT_S)


class DockerRunner(StoppableRunner):
    """One throwaway container per command: workspace mounted, no network, CPU and memory capped."""

    def __init__(
        self, config: SandboxConfig, dockerfile: str = SANDBOX_DOCKERFILE, context: Path | None = None
    ) -> None:
        """`dockerfile` makes the image if it is missing, from the files in `context` if it copies any."""
        super().__init__()
        self.config = config
        self.dockerfile = dockerfile
        self.context = context
        self._image_lock = threading.Lock()
        self._image_ready = False
        self._image_problem = ""

    @cached_property
    def _as_host_user(self) -> list[str]:
        """Docker options that make the files a command writes belong to the user of the harness.

        On Linux they would belong to root, and the harness could not discard them after a failed attempt. Where Docker
        maps the container's users to others of the host, its root is the right one or no user is. A program that does
        not answer `docker info` as Docker does, like Podman, may map them too, so it keeps root as well.
        """
        question = "{{.OperatingSystem}} {{json .SecurityOptions}}"
        info = run_program(["docker", "info", "--format", question], self._stopped)
        if info.returncode != 0 or any(sign in info.stdout for sign in ("Docker Desktop", "rootless", "userns")):
            return []
        # the image has no name and no home for that user; caches in the workspace may still belong to root
        environment = ("USER=harness", "HOME=/tmp", "RUFF_CACHE_DIR=/tmp/ruff", "MYPY_CACHE_DIR=/tmp/mypy")
        return ["--user", f"{os.getuid()}:{os.getgid()}", *(part for value in environment for part in ("--env", value))]

    def ensure_image(self) -> None:
        """Builds the image if it is missing: once, however many threads need it."""
        with self._image_lock:
            if self._image_problem:
                raise SandboxError(self._image_problem)
            if not self._image_ready:
                self._build_image()

    def _build_image(self) -> None:
        try:
            present = run_program(["docker", "image", "inspect", self.config.image], self._stopped)
        except FileNotFoundError:
            raise SandboxError(
                "the sandbox needs the program 'docker', which is not installed or not on the PATH"
            ) from None
        if present.returncode != 0:
            source = ["-f", "-", str(self.context)] if self.context else ["-"]
            command = ["docker", "build", "-t", self.config.image, *source]
            build = run_program(command, self._stopped, input=self.dockerfile)
            if build.returncode != 0:
                self._image_problem = f"could not build the sandbox image: {build.stderr[-500:]}"
                raise SandboxError(self._image_problem)
        self._image_ready = True

    def _run(self, argv: list[str], cwd: Path, timeout: float) -> Outcome:
        self.ensure_image()
        root = cwd.resolve()
        name = f"harness-{uuid.uuid4().hex[:12]}"
        docker = [
            "docker",
            "run",
            "--rm",
            "--name",
            name,
            "--network",
            "none",
            "--memory",
            self.config.memory,
            "--cpus",
            str(self.config.cpus),
            "--pids-limit",
            "256",
            "--cap-drop",
            "MKNOD",
            *self._as_host_user,
            "-v",
            f"{root}:/workspace",
            *read_only_mounts(root),
            "-w",
            "/workspace",
            self.config.image,
            *argv,
        ]
        try:
            return _completed(run_program(docker, self._stopped, timeout))
        except BaseException as exc:  # the container does not end with the program that started it
            remove_container(name)
            if isinstance(exc, subprocess.TimeoutExpired):
                return Outcome(-1, "", timed_out=True)
            raise


def make_runner(config: SandboxConfig) -> StoppableRunner:
    return DockerRunner(config) if config.kind == "docker" else LocalRunner()


def parse_command(command: str, allow: list[str]) -> list[str]:
    try:
        argv = shlex.split(command)
    except ValueError as exc:
        raise ToolError(f"cannot parse command: {exc}") from None
    if not argv:
        raise ToolError("empty command")
    if argv[0] not in allow:
        raise ToolError(f"'{argv[0]}' is not allowed. Allowed programs: {', '.join(allow)}")
    return argv


def keep_head_and_tail(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    """Errors are usually at the end of the output, so keep both ends."""
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n… [{len(text) - limit} characters cut] …\n{text[-half:]}"


class CommandArgs(BaseModel):
    command: str = Field(description="Command line, e.g. 'pytest -q tests/test_app.py'. No shell features.")


def command_tool(ws: Workspace, runner: Runner, config: SandboxConfig) -> StructuredTool:
    def run_command(command: str) -> str:
        argv = parse_command(command, config.allow)
        outcome = runner.run(argv, ws.root, config.timeout_s)
        if outcome.timed_out:
            raise ToolError(f"'{command}' was stopped after {config.timeout_s:.0f}s")
        return f"exit code {outcome.exit_code}\n{keep_head_and_tail(outcome.output.strip())}"

    allowed = ", ".join(config.allow)
    return make_tool(
        "run_command",
        f"Run a program in the workspace sandbox (no network). Allowed: {allowed}.",
        CommandArgs,
        run_command,
    )
