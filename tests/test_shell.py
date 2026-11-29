import shutil
import subprocess
from pathlib import Path

import pytest

from harness.config import SandboxConfig
from harness.model import ToolCall
from harness.tools import Toolbox
from harness.tools.files import Workspace
from harness.tools.shell import (
    DockerRunner,
    LocalRunner,
    Outcome,
    command_tool,
    keep_head_and_tail,
    parse_command,
)

CONFIG = SandboxConfig(kind="local", timeout_s=5)


class Recorder:
    def __init__(self, outcome: Outcome) -> None:
        self.outcome = outcome
        self.argv: list[str] = []

    def run(self, argv: list[str], cwd: Path, timeout: float) -> Outcome:
        self.argv = argv
        return self.outcome


def run(ws: Workspace, runner: object, command: str) -> str:
    tool = command_tool(ws, runner, CONFIG)  # type: ignore[arg-type]
    return Toolbox([tool]).execute(ToolCall("c", "run_command", {"command": command})).text


def test_allowlist() -> None:
    assert parse_command("pytest -q 'tests/test a.py'", ["pytest"]) == ["pytest", "-q", "tests/test a.py"]
    for bad in ("rm -rf /", "curl http://x", "", "pytest 'unclosed"):
        with pytest.raises(Exception):  # noqa: B017 - ToolError, checked by message in the next test
            parse_command(bad, ["pytest"])


def test_refused_commands_never_run(tmp_path: Path) -> None:
    recorder = Recorder(Outcome(0, ""))
    assert "'rm' is not allowed" in run(Workspace(tmp_path), recorder, "rm -rf .")
    assert recorder.argv == []


def test_reports_exit_code_and_output(tmp_path: Path) -> None:
    assert run(Workspace(tmp_path), Recorder(Outcome(1, "2 failed\n")), "pytest") == "exit code 1\n2 failed"


def test_timeouts_are_reported(tmp_path: Path) -> None:
    assert "was stopped after 5s" in run(Workspace(tmp_path), Recorder(Outcome(-1, "", timed_out=True)), "pytest")


def test_long_output_keeps_both_ends() -> None:
    text = keep_head_and_tail("start" + "x" * 20_000 + "the error", limit=100)
    assert text.startswith("start") and text.endswith("the error") and "characters cut" in text


def test_local_runner(tmp_path: Path) -> None:
    (tmp_path / "hello.txt").write_text("hi")
    assert run(Workspace(tmp_path), LocalRunner(), "cat hello.txt") == "exit code 0\nhi"
    assert LocalRunner().run(["no-such-program-xyz"], tmp_path, 5).exit_code == 127


def docker_available() -> bool:
    return (
        shutil.which("docker") is not None and subprocess.run(["docker", "info"], capture_output=True).returncode == 0
    )


@pytest.mark.docker
@pytest.mark.skipif(not docker_available(), reason="Docker is not running")
def test_docker_sandbox_has_no_network(tmp_path: Path) -> None:
    runner = DockerRunner(SandboxConfig())
    (tmp_path / "net.py").write_text(
        "import socket\ntry:\n    socket.create_connection(('1.1.1.1', 53), timeout=3)\n    print('online')\n"
        "except OSError:\n    print('offline')\n"
    )
    outcome = runner.run(["python", "net.py"], tmp_path, 120)
    assert outcome.exit_code == 0 and outcome.output.strip() == "offline"
    assert runner.run(["pytest", "--version"], tmp_path, 60).exit_code == 0


def test_docker_mounts_the_absolute_workspace_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []

    def fake_run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "ws").mkdir()
    runner = DockerRunner(SandboxConfig())
    runner._image_ready = True
    runner.run(["ls"], Path("ws"), 5)
    assert f"{(tmp_path / 'ws').resolve()}:/workspace" in seen[0]
