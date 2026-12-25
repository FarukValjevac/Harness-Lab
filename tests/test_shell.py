import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import call_tool

from harness.config import SandboxConfig
from harness.job import Job
from harness.parts.tools import SandboxError
from harness.repo import commit, discard_changes
from harness.task import TaskSpec
from harness.tools.files import PROTECTED, Workspace
from harness.tools.shell import (
    STOP_SIGNALS,
    DockerRunner,
    LocalRunner,
    Outcome,
    command_tool,
    keep_head_and_tail,
    parse_command,
    spellings,
    stopped_once,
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
    return call_tool([tool], "run_command", command=command)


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


PROTECTED_PROBE = """
import os, shutil
def refused(action, *args):
    try:
        action(*args)
    except OSError:
        return True
    return False
for name in (".git", ".harness"):
    assert os.path.isdir(name), name
    assert refused(open, name + "/new", "w"), name + " create"
    assert refused(os.mkdir, name + "/dir"), name + " mkdir"
    assert refused(os.rename, name, "moved"), name + " rename"
    assert refused(os.rmdir, name), name + " remove"
    for entry in os.scandir(name):
        assert refused(os.rename, entry.path, name + "/moved"), entry.path + " rename"
        if entry.is_file():
            assert refused(open, entry.path, "a"), entry.path + " write"
            assert refused(os.remove, entry.path), entry.path + " remove"
os.mkdir("pkg")
open("pkg/new.py", "w").write("x = 1\\n")
os.rename("pkg/new.py", "pkg/kept.py")
print("ok")
"""


@pytest.mark.docker
@pytest.mark.skipif(not docker_available(), reason="Docker is not running")
@pytest.mark.parametrize("started", [True, False], ids=["existing job", "no folders yet"])
def test_git_metadata_and_job_state_are_read_only_in_the_sandbox(tmp_path: Path, started: bool) -> None:
    job = Job(tmp_path)
    specs = [TaskSpec(id="one", goal="Create the file one.py", acceptance=["the file exists"])]
    if started:
        job.start(specs)
        for extra in ("", "-wal", "-shm"):
            job.checkpoint_file.with_name(job.checkpoint_file.name + extra).touch()
    (tmp_path / "test_ok.py").write_text("def test_ok() -> None:\n    assert True\n")
    runner = DockerRunner(SandboxConfig())
    outcome = runner.run(["python", "-c", PROTECTED_PROBE], tmp_path, 60)
    assert outcome.output.strip() == "ok"
    assert (tmp_path / "pkg" / "kept.py").read_text() == "x = 1\n"
    for argv in (["pytest", "-q"], ["ruff", "check", "."]):
        result = runner.run(argv, tmp_path, 60)
        assert result.exit_code == 0, result.output
    for name in (".git", ".harness"):
        assert (tmp_path / name).stat().st_uid == os.getuid()
    if started:
        commit(tmp_path, "feat: work from the sandbox")
    job.start(specs, start_over=started)
    assert (tmp_path / ".git" / "HEAD").is_file() and job.next_open() is not None


@pytest.mark.docker
@pytest.mark.skipif(not docker_available(), reason="Docker is not running")
def test_a_failed_attempt_with_files_from_the_sandbox_can_be_discarded(tmp_path: Path) -> None:
    job = Job(tmp_path)
    job.start([TaskSpec(id="one", goal="Create the file one.py", acceptance=["the file exists"])])
    runner = DockerRunner(SandboxConfig())
    script = "import os; os.makedirs('pkg/deep'); open('pkg/deep/new.py', 'w').write('x = 1\\n')"
    for argv in (["python", "-c", script], ["mypy", "pkg"], ["ruff", "check", "pkg"], ["pytest", "-q"]):
        result = runner.run(argv, tmp_path, 60)
        assert "Error" not in result.output and "ermission" not in result.output, result.output
    assert {path.stat().st_uid for path in tmp_path.rglob("*")} == {os.getuid()}
    discard_changes(tmp_path)
    assert not (tmp_path / "pkg").exists()


@pytest.mark.docker
@pytest.mark.skipif(not docker_available(), reason="Docker is not running")
def test_a_workspace_with_caches_of_root_still_passes_the_checks(tmp_path: Path) -> None:
    (tmp_path / "test_ok.py").write_text("def test_ok() -> None:\n    assert True\n")
    runner = DockerRunner(SandboxConfig())
    runner.ensure_image()
    as_root = "ruff check . && mypy . && pytest -q"
    mount = f"{tmp_path}:/workspace"
    subprocess.run(
        ["docker", "run", "--rm", "-v", mount, "-w", "/workspace", runner.config.image, "sh", "-c", as_root], check=True
    )
    for argv in (["ruff", "check", "."], ["mypy", "."], ["pytest", "-q"]):
        result = runner.run(argv, tmp_path, 60)
        assert result.exit_code == 0, result.output


@pytest.fixture
def docker_calls(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    seen: list[list[str]] = []

    def fake_run(argv: list[str], *args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr("harness.tools.shell.run_program", fake_run)
    return seen


def test_docker_mounts_the_absolute_workspace_path(
    tmp_path: Path, docker_calls: list[list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "ws").mkdir()
    DockerRunner(SandboxConfig()).run(["ls"], Path("ws"), 5)
    assert f"{(tmp_path / 'ws').resolve()}:/workspace" in docker_calls[-1]


@pytest.mark.parametrize(
    ("answer", "mapped"),
    [
        ('Ubuntu 24.04.1 LTS ["name=seccomp,profile=builtin"]', False),
        ('Ubuntu 24.04.1 LTS ["name=rootless"]', True),
        ('Ubuntu 24.04.1 LTS ["name=userns"]', True),
        ('Docker Desktop ["name=seccomp,profile=unconfined"]', True),
        (None, True),
    ],
)
def test_files_from_the_sandbox_belong_to_the_user_of_the_harness(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answer: str | None, mapped: bool
) -> None:
    seen: list[list[str]] = []

    def fake_run(argv: list[str], *_: object) -> subprocess.CompletedProcess[str]:
        seen.append(argv)
        if argv[1] != "info":
            return subprocess.CompletedProcess(argv, 0, "", "")
        return subprocess.CompletedProcess(argv, int(answer is None), answer or "", "")

    monkeypatch.setattr("harness.tools.shell.run_program", fake_run)
    runner = DockerRunner(SandboxConfig())
    for _ in range(2):
        runner.run(["ls"], tmp_path, 5)
        assert (f"{os.getuid()}:{os.getgid()}" in seen[-1]) is not mapped
        # ruff and some versions of mypy fail on a cache in the workspace that belongs to root
        assert ({"RUFF_CACHE_DIR=/tmp/ruff", "MYPY_CACHE_DIR=/tmp/mypy"} <= set(seen[-1])) is not mapped
    assert sum(argv[1] == "info" for argv in seen) == 1


def test_a_missing_docker_program_is_an_error_to_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(SandboxError, match="needs the program 'docker'"):
        DockerRunner(SandboxConfig()).run(["ls"], tmp_path, 5)


def test_every_spelling_of_a_protected_folder_is_mounted_read_only(
    tmp_path: Path, docker_calls: list[list[str]]
) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / ".GIT").symlink_to(".git")
    (tmp_path / ".harness").mkdir()
    (tmp_path / ".harne\u017fs").symlink_to(".harness")
    (tmp_path / ".Git").mkdir()  # a folder of its own, not another name for .git
    DockerRunner(SandboxConfig()).run(["ls"], tmp_path, 5)
    read_only = [arg.removesuffix(":ro").split(":")[-1] for arg in docker_calls[-1] if arg.endswith(":ro")]
    assert sorted(read_only) == [
        "/workspace/.GIT",
        "/workspace/.git",
        "/workspace/.harness",
        "/workspace/.harne\u017fs",
    ]


@pytest.mark.parametrize("name", sorted(PROTECTED))
def test_spellings_match_what_the_file_tools_refuse(name: str) -> None:
    found = spellings(name)
    assert {spelling.casefold() for spelling in found} == {name}
    for char in map(chr, range(sys.maxunicode + 1)):
        for at in range(len(name)):
            if name.startswith(char.casefold(), at):
                assert name[:at] + char + name[at + len(char.casefold()) :] in found


def test_a_symlinked_protected_folder_is_refused(tmp_path: Path, docker_calls: list[list[str]]) -> None:
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / ".git").symlink_to("elsewhere")
    with pytest.raises(SandboxError, match="symbolic link"):
        DockerRunner(SandboxConfig()).run(["ls"], tmp_path, 5)


def test_a_link_into_a_closed_folder_does_not_stop_the_sandbox(
    tmp_path: Path, docker_calls: list[list[str]], no_entry: Path
) -> None:
    (tmp_path / ".GIT").symlink_to(no_entry)
    assert DockerRunner(SandboxConfig()).run(["ls"], tmp_path, 5).exit_code == 0


@pytest.mark.docker
@pytest.mark.skipif(not docker_available(), reason="Docker is not running")
def test_the_sandbox_cannot_create_device_files(tmp_path: Path) -> None:
    script = "import os, stat; os.mknod('null', stat.S_IFCHR | 0o600, os.makedev(1, 3))"
    outcome = DockerRunner(SandboxConfig()).run(["python", "-c", script], tmp_path, 60)
    assert "PermissionError" in outcome.output and not (tmp_path / "null").exists()


SOON = 10


class Waiting:
    """Something another thread waits for."""

    def __init__(self, wait: Callable[[], object]) -> None:
        self.ended: list[BaseException] = []

        def run() -> None:
            try:
                wait()
            except BaseException as exc:
                self.ended.append(exc)

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def end(self) -> BaseException:
        self.thread.join(SOON)
        assert not self.thread.is_alive()
        return self.ended[0]


def test_interrupting_a_runner_ends_the_command_with_all_it_started(tmp_path: Path) -> None:
    child = "import time, pathlib; pathlib.Path('child').touch(); time.sleep(600)"
    parent = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {child!r}])"
    runner = LocalRunner()
    command = Waiting(lambda: runner.run([sys.executable, "-c", parent], tmp_path, 600))
    deadline = time.monotonic() + SOON
    while not (tmp_path / "child").exists():
        assert time.monotonic() < deadline
        time.sleep(0.01)
    runner.interrupt()
    assert isinstance(command.end(), KeyboardInterrupt)
    with pytest.raises(KeyboardInterrupt):
        runner.run(["true"], tmp_path, 5)


def test_a_command_over_its_time_is_stopped_and_long_output_is_kept(tmp_path: Path) -> None:
    runner = LocalRunner()
    assert runner.run([sys.executable, "-c", "import time; time.sleep(600)"], tmp_path, 0.3).timed_out
    slow = "import time; print('x' * 100_000, flush=True); time.sleep(0.3); print('end')"
    outcome = runner.run([sys.executable, "-c", slow], tmp_path, 60)
    assert outcome.exit_code == 0 and len(outcome.output) == 100_005


DOCKER = """#!/bin/sh
echo "$*" >> "$DOCKER_LOG"
case "$1" in
    image) exit 1 ;;
    build) cat > "$DOCKER_LOG.stdin"; sleep 0.3; echo "no space" >&2; exit "$BUILD_EXIT" ;;
    run)
        if [ -n "$CTRL_C" ]; then kill -INT "$CTRL_C"; fi
        if [ -n "$HANG" ]; then exec sleep 600; fi ;;
    rm)
        if [ -n "$UNKNOWN" ] && [ "$(grep -c "^rm" "$DOCKER_LOG")" -le "$UNKNOWN" ]; then
            echo "Error response from daemon: No such container: $3" >&2; exit 1
        fi
        if [ -n "$CTRL_C" ]; then kill -INT "$CTRL_C"; fi
        sleep 0.3; echo "removed $3 $(ps -o pgid= -p $$)" >> "$DOCKER_LOG" ;;
esac
"""


@pytest.fixture
def docker_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    program = tmp_path / "bin" / "docker"
    program.parent.mkdir()
    program.write_text(DOCKER)
    program.chmod(0o755)
    monkeypatch.setenv("PATH", str(program.parent), prepend=":")
    monkeypatch.setenv("DOCKER_LOG", str(tmp_path / "log"))
    monkeypatch.setenv("BUILD_EXIT", "0")
    monkeypatch.setenv("HANG", "")
    monkeypatch.setenv("CTRL_C", "")
    monkeypatch.setenv("UNKNOWN", "")
    return tmp_path / "log"


def wait_for(log: Path, name: str) -> None:
    deadline = time.monotonic() + SOON
    while not (log.exists() and commands(log, name)):
        assert time.monotonic() < deadline
        time.sleep(0.01)


def commands(log: Path, name: str) -> list[list[str]]:
    return [line.split() for line in log.read_text().splitlines() if line.startswith(name)]


@pytest.mark.parametrize("works", [True, False])
def test_threads_that_need_the_sandbox_image_build_it_once(
    tmp_path: Path, docker_log: Path, monkeypatch: pytest.MonkeyPatch, works: bool
) -> None:
    monkeypatch.setenv("BUILD_EXIT", "0" if works else "1")
    runner, got = DockerRunner(SandboxConfig()), []

    def run(number: int) -> None:
        (tmp_path / str(number)).mkdir()
        try:
            got.append(str(runner.run(["ls"], tmp_path / str(number), SOON).exit_code))
        except SandboxError as exc:
            got.append(str(exc).strip())

    threads = [threading.Thread(target=run, args=[n]) for n in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert got == ["0" if works else "could not build the sandbox image: no space"] * 4
    assert len(commands(docker_log, "build")) == 1
    assert "FROM python" in docker_log.with_name("log.stdin").read_text()


@pytest.mark.parametrize("ends", ["interrupt", "timeout"])
def test_a_container_ends_with_its_command(
    tmp_path: Path, docker_log: Path, monkeypatch: pytest.MonkeyPatch, ends: str
) -> None:
    monkeypatch.setenv("HANG", "1")
    runner = DockerRunner(SandboxConfig())
    if ends == "timeout":
        assert runner.run(["cat"], tmp_path, 0.5).timed_out
    else:
        command = Waiting(lambda: runner.run(["cat"], tmp_path, 600))
        wait_for(docker_log, "run")
        runner.interrupt()
        assert commands(docker_log, "removed")  # it waits for that, but not for the thread
        assert isinstance(command.end(), KeyboardInterrupt)
    [started], [removed] = commands(docker_log, "run"), commands(docker_log, "removed")
    assert removed[1] == started[started.index("--name") + 1]


def test_a_container_that_docker_does_not_know_yet_is_removed_once_it_does(
    tmp_path: Path, docker_log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HANG", "1")
    monkeypatch.setenv("UNKNOWN", "2")
    assert DockerRunner(SandboxConfig()).run(["cat"], tmp_path, 0.5).timed_out
    assert len(commands(docker_log, "rm")) == 3 and len(commands(docker_log, "removed")) == 1


def test_a_docker_that_does_not_answer_is_not_waited_for(
    tmp_path: Path, docker_log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HANG", "1")
    monkeypatch.setattr("harness.tools.shell.REMOVAL_WAIT_S", 0.01)
    assert DockerRunner(SandboxConfig()).run(["cat"], tmp_path, 0.5).timed_out
    assert not commands(docker_log, "removed")
    wait_for(docker_log, "removed")  # it goes on by itself


def test_a_second_ctrl_c_does_not_keep_a_container(
    tmp_path: Path, docker_log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HANG", "1")
    monkeypatch.setenv("CTRL_C", str(os.getpid()))  # one from `docker run` and one from `docker rm`
    with pytest.raises(KeyboardInterrupt):
        DockerRunner(SandboxConfig()).run(["cat"], tmp_path, 600)
    wait_for(docker_log, "removed")  # the second one ended the wait for it
    [[_, _, group]] = commands(docker_log, "removed")
    assert int(group) != os.getpgrp()  # or a terminal would send Ctrl-C to `docker rm` too


def test_of_several_stop_signals_only_the_first_is_raised() -> None:
    before = [signal.getsignal(number) for number in STOP_SIGNALS]
    with stopped_once():
        with pytest.raises(KeyboardInterrupt):
            signal.pthread_sigmask(signal.SIG_BLOCK, STOP_SIGNALS)
            for number in STOP_SIGNALS:
                signal.raise_signal(number)
            signal.pthread_sigmask(signal.SIG_UNBLOCK, STOP_SIGNALS)  # now all arrive at once
        for number in STOP_SIGNALS:
            signal.raise_signal(number)
    assert [signal.getsignal(number) for number in STOP_SIGNALS] == before


def test_a_signal_that_nohup_ignores_stays_ignored() -> None:
    before = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        with stopped_once():
            signal.raise_signal(signal.SIGHUP)
        assert signal.getsignal(signal.SIGHUP) is signal.SIG_IGN
    finally:
        signal.signal(signal.SIGHUP, before)
