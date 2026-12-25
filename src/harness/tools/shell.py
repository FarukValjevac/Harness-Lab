"""Run commands for the agent: only allowlisted programs, inside a container without network."""

import itertools
import os
import shlex
import subprocess
import uuid
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Protocol

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from harness.config import SandboxConfig
from harness.parts.tools import MAX_OUTPUT_CHARS, SandboxError, ToolError, make_tool
from harness.tools.files import PROTECTED, Workspace

SANDBOX_DOCKERFILE = """\
FROM python:3.12-slim
RUN pip install --no-cache-dir pytest ruff mypy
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


def _completed(proc: subprocess.CompletedProcess[str]) -> Outcome:
    return Outcome(proc.returncode, proc.stdout + proc.stderr)


class LocalRunner:
    """No isolation at all. For tests and for machines without Docker, on explicit opt-in."""

    def run(self, argv: list[str], cwd: Path, timeout: float) -> Outcome:
        try:
            return _completed(subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout))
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


class DockerRunner:
    """One throwaway container per command: workspace mounted, no network, CPU and memory capped."""

    def __init__(self, config: SandboxConfig) -> None:
        self.config = config
        self._image_ready = False

    @cached_property
    def _as_host_user(self) -> list[str]:
        """Docker options that make the files a command writes belong to the user of the harness.

        On Linux they would belong to root, and the harness could not discard them after a failed attempt. Where Docker
        maps the container's users to others of the host, its root is the right one or no user is. A program that does
        not answer `docker info` as Docker does, like Podman, may map them too, so it keeps root as well.
        """
        question = "{{.OperatingSystem}} {{json .SecurityOptions}}"
        info = subprocess.run(["docker", "info", "--format", question], capture_output=True, text=True)
        if info.returncode != 0 or any(sign in info.stdout for sign in ("Docker Desktop", "rootless", "userns")):
            return []
        # the image has no name and no home for that user; caches in the workspace may be root's, from an earlier version
        environment = ("USER=harness", "HOME=/tmp", "RUFF_CACHE_DIR=/tmp/ruff", "MYPY_CACHE_DIR=/tmp/mypy")
        return ["--user", f"{os.getuid()}:{os.getgid()}", *(part for value in environment for part in ("--env", value))]

    def ensure_image(self) -> None:
        if self._image_ready:
            return
        try:
            present = subprocess.run(["docker", "image", "inspect", self.config.image], capture_output=True)
        except FileNotFoundError:
            raise SandboxError(
                "the sandbox needs the program 'docker', which is not installed or not on the PATH"
            ) from None
        if present.returncode != 0:
            build = subprocess.run(
                ["docker", "build", "-t", self.config.image, "-"],
                input=SANDBOX_DOCKERFILE,
                capture_output=True,
                text=True,
            )
            if build.returncode != 0:
                raise SandboxError(f"could not build the sandbox image: {build.stderr[-500:]}")
        self._image_ready = True

    def run(self, argv: list[str], cwd: Path, timeout: float) -> Outcome:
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
            return _completed(subprocess.run(docker, capture_output=True, text=True, timeout=timeout))
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "kill", name], capture_output=True)
            return Outcome(-1, "", timed_out=True)


def make_runner(config: SandboxConfig) -> Runner:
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
