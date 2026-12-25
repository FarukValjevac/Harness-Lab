import os
import sys
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

import pytest
from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool

from harness.config import HarnessConfig, Part
from harness.improve_code import ANSWERS, NEED_ANSWERS
from harness.job import Job
from harness.repo import git
from harness.task import TaskSpec

LANGSMITH = ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING", "LANGCHAIN_TRACING_V2")
LANGFUSE = ("LANGFUSE_SECRET_KEY", "LANGFUSE_PROJECT_ID", "LANGFUSE_BASE_URL")
for name in (*LANGSMITH, *LANGFUSE):
    os.environ.pop(name, None)  # no test sends its runs anywhere


answer_folders = tuple(f"{Path(__file__).parent.parent / folder}{os.sep}" for folder in ANSWERS)
answers_read: list[str] = []


def note_answers(event: str, args: tuple[object, ...]) -> None:
    if event == "open" and str(args[0]).startswith(answer_folders):
        answers_read.append(str(args[0]))


sys.addaudithook(note_answers)


@pytest.fixture(autouse=True)
def answers_are_only_read_by_the_tests_that_say_so(request: pytest.FixtureRequest) -> Iterator[None]:
    """A change to the code is checked without the answers, so there every other test has to pass without them."""
    answers_read.clear()
    yield
    if answers_read and not request.node.nodeid.startswith(NEED_ANSWERS):
        pytest.fail(f"it read {answers_read[0]}, so it has to be in NEED_ANSWERS of improve_code.py")


def call_tool(tools: Sequence[BaseTool], tool_name: str, /, **args: object) -> str:
    """What the agent reads after calling a tool."""
    tool = next(t for t in tools if t.name == tool_name)
    message = tool.invoke({"type": "tool_call", "id": "c", "name": tool_name, "args": args})
    assert isinstance(message, ToolMessage)
    return str(message.content)


def without(*names: Part) -> list[Part]:
    """Every part but these."""
    return [part for part in HarnessConfig().parts if part not in names]


@dataclass
class NestedRepo:
    """A job whose workspace contains a second repository, `sub`, with programs in its own configuration."""

    job: Job
    marker: Path
    trace: Path

    def add_nested_commit(self) -> None:
        git(self.job.root / "sub", "-c", "core.fsmonitor=false", "commit", "-q", "--allow-empty", "-m", "second")
        self.marker.unlink(missing_ok=True)
        self.trace.write_text("")

    def was_entered(self) -> bool:
        return self.marker.exists() or "cd sub" in self.trace.read_text()


@pytest.fixture
def nested(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> NestedRepo:
    root = tmp_path / "ws"
    sub = root / "sub"
    sub.mkdir(parents=True)
    (root / "a.txt").write_text("one\n")
    (root / ".gitmodules").write_text('[submodule "sub"]\n\tpath = sub\n\turl = ./sub\n\tignore = none\n')
    (sub / "b.txt").write_text("one\n")
    (sub / ".gitattributes").write_text("*.txt filter=mark\n")
    git(sub, "init", "-q")
    git(sub, "add", "-A")
    git(sub, "commit", "-qm", "first")

    job = Job(root)
    job.start([TaskSpec(id="one", goal="Change a.txt and nothing else", acceptance=["it changed"])])
    assert "160000" in git(root, "ls-files", "-s").stdout
    # settings a user may have, in the workspace's own repository
    git(root, "config", "submodule.recurse", "true")
    git(root, "config", "submodule.sub.active", "true")
    git(root, "config", "diff.submodule", "diff")

    marker, trace = tmp_path / "marker", tmp_path / "trace"
    program = tmp_path / "program.sh"
    program.write_text(f"#!/bin/sh\ntouch '{marker}'\ncat\n")
    program.chmod(0o755)
    for key in ("core.fsmonitor", "filter.mark.clean", "filter.mark.smudge", "diff.external"):
        git(sub, "config", key, str(program))
    (sub / "b.txt").write_text("two\n")  # the same size with another time, so git has to read the content
    os.utime(sub / "b.txt", (1_000_000_000, 1_000_000_000))
    (root / "a.txt").write_text("two\n")
    trace.touch()
    monkeypatch.setenv("GIT_TRACE", str(trace))
    return NestedRepo(job, marker, trace)


@pytest.fixture
def no_entry(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """A path in a folder that the current user may not enter."""
    if os.geteuid() == 0:
        pytest.skip("root may enter every folder")
    folder = tmp_path_factory.mktemp("closed")
    (folder / "file.py").write_text("import httpx\n")
    folder.chmod(0)
    yield folder / "file.py"
    folder.chmod(0o700)
