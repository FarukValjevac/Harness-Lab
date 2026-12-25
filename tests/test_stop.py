import socket
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from harness.config import ModelConfig, SandboxConfig
from harness.models import RateLimiter, chat_model
from harness.parts.tools import SandboxError
from harness.stop import Interruptible, Stop
from harness.tools.shell import DockerRunner, LocalRunner

SOON = 10
KEYS = {"ANTHROPIC_API_KEY": "a-key"}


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


@pytest.fixture
def silent() -> Iterator[socket.socket]:
    """A server that accepts connections and never answers."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(SOON)
        yield server


def url(server: socket.socket) -> str:
    return f"http://127.0.0.1:{server.getsockname()[1]}"


@pytest.mark.parametrize("provider", ["openai-compatible", "anthropic"])
def test_interrupting_a_model_ends_the_call_under_way_and_every_later_one(
    silent: socket.socket, provider: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    model = chat_model(ModelConfig(provider=provider, model="m", base_url=url(silent)), KEYS)
    assert isinstance(model, Interruptible)
    call = Waiting(lambda: model.invoke("x"))
    connection, _ = silent.accept()
    assert connection.recv(1)  # the request is on its way
    model.interrupt()
    assert isinstance(call.end(), KeyboardInterrupt)
    with pytest.raises(KeyboardInterrupt):
        model.invoke("x")
    connection.close()


def test_interrupting_one_model_leaves_the_others_alone() -> None:
    one, other = (chat_model(ModelConfig(requests_per_minute=1), {}) for _ in range(2))
    assert isinstance(one, Interruptible) and isinstance(other.rate_limiter, RateLimiter)
    one.interrupt()
    other.rate_limiter.stopped.check()


def test_interrupting_a_model_ends_the_wait_for_its_rate_limit() -> None:
    model = chat_model(ModelConfig(requests_per_minute=0.01), {})
    assert isinstance(model, Interruptible) and model.rate_limiter is not None
    limiter = model.rate_limiter
    assert limiter.acquire() and not limiter.acquire(blocking=False)
    wait = Waiting(limiter.acquire)
    model.interrupt()
    assert isinstance(wait.end(), KeyboardInterrupt)


def test_threads_share_one_rate_limit() -> None:
    limiter = chat_model(ModelConfig(requests_per_minute=0.01), {}).rate_limiter
    assert limiter is not None
    got: list[bool] = []
    threads = [threading.Thread(target=lambda: got.append(limiter.acquire(blocking=False))) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert got.count(True) == 1


def test_a_page_under_way_ends_too(silent: socket.socket) -> None:
    stop = Stop()
    with httpx.Client(timeout=60, trust_env=False) as client:
        stop.watch(client)
        page = Waiting(lambda: client.get(url(silent)))
        connection, _ = silent.accept()
        assert connection.recv(1)
        stop.set()
        assert isinstance(page.end(), httpx.HTTPError)
        with pytest.raises(KeyboardInterrupt):
            client.get(url(silent))
        connection.close()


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
    run) if [ -n "$HANG" ]; then exec sleep 600; fi ;;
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
    return tmp_path / "log"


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
        deadline = time.monotonic() + SOON
        while not (docker_log.exists() and commands(docker_log, "run")):
            assert time.monotonic() < deadline
            time.sleep(0.01)
        runner.interrupt()
        assert isinstance(command.end(), KeyboardInterrupt)
    [started], [removed] = commands(docker_log, "run"), commands(docker_log, "rm")
    assert removed == ["rm", "--force", started[started.index("--name") + 1]]
