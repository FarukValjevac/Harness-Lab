import io
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from harness.cli import main
from harness.job import Job
from harness.lessons import accept_lessons, add_lessons, analyse, failures_markdown, proposals
from harness.parts import Budget
from harness.parts.screener import WARNINGS
from harness.parts.tools import ToolError
from harness.task import TaskSpec
from harness.trace import Tracer


def trace(base: Path, name: str, events: list[tuple[str, dict[str, Any]]]) -> Path:
    tracer = Tracer(base / name, secrets=[])
    for event, data in events:
        tracer.emit(event, data)
    return tracer.path


MISS: tuple[str, dict[str, Any]] = (
    "tool",
    {"name": "edit_file", "ok": False, "output": "error: the text to replace was not found in a.py."},
)
PYTEST: tuple[str, dict[str, Any]] = (
    "checks",
    {"results": [{"name": "pytest", "ok": False, "report": "1 failed"}, {"name": "ruff", "ok": True}]},
)


def runs(tmp_path: Path) -> list[Path]:
    return [
        trace(tmp_path, "one", [MISS, MISS, PYTEST, ("stop", {"status": "max_steps", "reason": "step limit"})]),
        trace(
            tmp_path,
            "two",
            [
                MISS,
                ("review", {"verdict": "reject", "reasons": ["no test"]}),
                ("stop", {"status": "done", "reason": "ok"}),
            ],
        ),
    ]


@pytest.mark.parametrize("status", ["max_steps", "timeout", "max_dollars"])
def test_every_limit_counts_as_the_same_failure(tmp_path: Path, status: str) -> None:
    report = analyse([trace(tmp_path, "one", [("stop", {"status": status, "reason": "limit"})])])
    assert report.counts() == {"step-limit": 1}


def test_a_missing_price_is_no_lesson_for_the_agent(tmp_path: Path) -> None:
    budget = Budget(max_dollars=1, spent=lambda: None)
    stop = ("stop", {"status": "max_dollars", "reason": budget.out_of_dollars()})
    report = analyse([trace(tmp_path, name, [stop]) for name in ("one", "two")])
    assert report.counts() == {"unknown-cost": 2} and proposals(report) == []


def test_failures_are_classified_once_per_run(tmp_path: Path) -> None:
    report = analyse(runs(tmp_path))
    assert report.runs == 2 and report.failed_runs == 1
    assert report.counts() == {"edit-miss": 2, "check:pytest": 1, "step-limit": 1, "review-reject": 1}
    page = failures_markdown(report, tmp_path)
    assert (
        "| edit-miss | 2 | edit_file: error: the text to replace was not found in a.py. ([trace](one/trace.html)) |"
        in page
    )


@pytest.mark.parametrize(
    ("error", "category", "example"),
    [
        (
            "error: the text was not found in a.py.\nx = 1",
            "edit-miss",
            "a_tool: error: the text was not found in a.py.",
        ),
        ("error: 'rm' is not allowed.", "refused-command", "error: 'rm' is not allowed."),
        ("error: unknown tool 'a_tool'.", "invalid-arguments", "error: unknown tool 'a_tool'."),
    ],
)
def test_the_example_is_the_error_and_not_the_warning_before_it(
    tmp_path: Path, error: str, category: str, example: str
) -> None:
    output = f"{WARNINGS['flagged']}\n\n{error}"
    [failure] = analyse(
        [trace(tmp_path, "one", [("tool", {"name": "a_tool", "ok": False, "output": output})])]
    ).failures
    assert (failure.category, failure.example) == (category, example)


@pytest.mark.parametrize("ending", [("stop", {"status": "reset", "reason": "full"}), ("crash", {"error": "a bug"})])
def test_a_run_counts_as_failed_when_the_job_went_on_after_a_failed_feature(tmp_path: Path, ending: Any) -> None:
    done = ("stop", {"status": "done", "reason": "ok"})
    one, two = ("feature", {"id": "one"}), ("feature", {"id": "two"})
    left = trace(tmp_path, "left", [one, ending, two, done])
    second_attempt = trace(tmp_path, "second", [one, ending, one, done, two, done])
    assert analyse([left]).failed_runs == 1
    assert analyse([second_attempt]).failed_runs == 0


def test_a_crash_is_no_lesson_for_the_agent(tmp_path: Path) -> None:
    report = analyse([trace(tmp_path, name, [("crash", {"error": "a bug"})]) for name in ("one", "two")])
    assert report.counts() == {"crash": 2} and proposals(report) == []


def test_only_repeated_failures_become_proposals(tmp_path: Path) -> None:
    found = proposals(analyse(runs(tmp_path)))
    assert [c for c, _, _ in found] == ["edit-miss"]


def test_lessons_are_added_once_under_a_heading(tmp_path: Path) -> None:
    agents = tmp_path / "AGENTS.md"
    agents.write_text("# Map\n")
    assert add_lessons(agents, ["Rule A"]) == ["Rule A"]
    assert add_lessons(agents, ["Rule A", "Rule B"]) == ["Rule B"]
    assert agents.read_text() == "# Map\n\n## Lessons learned\n- Rule A\n- Rule B\n"


def test_only_confirmed_lessons_are_added_and_committed(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "AGENTS.md").write_text("# Map\n")
    subprocess.run(["git", "-C", str(ws), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(ws), "add", "."], check=True)
    subprocess.run(
        ["git", "-C", str(ws), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"], check=True
    )
    report = analyse(runs(tmp_path))

    assert accept_lessons(report, ws, ask=lambda _: "n") == []
    assert (ws / "AGENTS.md").read_text() == "# Map\n"

    added = accept_lessons(report, ws, ask=lambda _: "y")
    assert added and "Read a file with read_file before editing it" in (ws / "AGENTS.md").read_text()
    log = subprocess.run(["git", "-C", str(ws), "log", "--format=%s", "-1"], capture_output=True, text=True).stdout
    assert log.strip() == "docs: add 1 lesson(s) learned from failed runs to AGENTS.md"


def test_lessons_are_written_only_inside_the_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("y\n"))
    runs(tmp_path / "runs")
    ws, outside = tmp_path / "ws", tmp_path / "outside.md"
    ws.mkdir()
    outside.write_text("# Map\n")
    (ws / "AGENTS.md").symlink_to(outside)
    assert main(["lessons", str(tmp_path / "runs"), "--workspace", str(ws)]) == 2
    assert "error: 'AGENTS.md' is outside the workspace" in capsys.readouterr().err
    assert outside.read_text() == "# Map\n"


@pytest.mark.parametrize("workspace", ["ws/app", "ws/out", "alias"])
def test_no_lessons_for_a_workspace_below_the_folder_of_a_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], workspace: str
) -> None:
    runs(tmp_path / "runs")
    ws, other = tmp_path / "ws", tmp_path / "other"
    for folder in (ws / "app", other):
        folder.mkdir(parents=True)
        (folder / "AGENTS.md").write_text("# Map\n")
    (ws / "out").symlink_to(other)
    (tmp_path / "alias").symlink_to("ws/app")
    Job(ws).start([TaskSpec(id="one", goal="Create the file one.py", acceptance=["it exists"])])
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.stdin", io.StringIO("y\n"))
    monkeypatch.setattr("harness.repo.subprocess.run", lambda *_, **__: pytest.fail("git was used"))
    assert main(["lessons", "--workspace", workspace]) == 2
    assert f"error: {workspace} is below {ws}, " in capsys.readouterr().err
    assert (ws / "app/AGENTS.md").read_text() == (other / "AGENTS.md").read_text() == "# Map\n"
    assert not (tmp_path / "runs/failures.md").exists()


def test_lessons_for_a_workspace_with_its_own_job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    runs(tmp_path / "runs")
    (tmp_path / "ws").mkdir()
    (tmp_path / "alias").symlink_to("ws")
    Job(tmp_path / "ws").start([TaskSpec(id="one", goal="Create the file one.py", acceptance=["it exists"])])
    monkeypatch.setattr("sys.stdin", io.StringIO("y\n"))
    assert main(["lessons", str(tmp_path / "runs"), "--workspace", str(tmp_path / "alias")]) == 0
    assert "Read a file with read_file" in (tmp_path / "ws/AGENTS.md").read_text()


def test_only_the_harness_own_traces_are_analysed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    runs(tmp_path)
    trace(tmp_path / "one", "workspace", [MISS])  # a file of that name in the workspace of an eval run
    assert main(["lessons", str(tmp_path)]) == 0
    assert "2 runs, 1 did not finish" in capsys.readouterr().out


def test_lessons_are_written_only_to_a_regular_file(tmp_path: Path) -> None:
    report = analyse(runs(tmp_path / "runs"))
    os.mkfifo(tmp_path / "AGENTS.md")
    with pytest.raises(ToolError, match="not a regular file"):
        accept_lessons(report, tmp_path, ask=lambda _: pytest.fail("asked before the file was checked"))
