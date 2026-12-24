from pathlib import Path
from typing import Any

import httpx
import pytest
from scripted import ScriptedModel, call, say

from harness.config import Config, HarnessConfig
from harness.job import Job
from harness.parts.tools import ToolError
from harness.session import run_job, run_session
from harness.task import TaskSpec
from harness.tools.files import Workspace
from harness.tools.shell import LocalRunner, Outcome

ADA = "https://en.wikipedia.org/wiki/Ada_Lovelace"
CODE = TaskSpec(id="one", goal="Create the file one.py", acceptance=["the file exists"])


def handler(request: httpx.Request) -> httpx.Response:
    page = {"title": "Ada Lovelace", "extract": "She is often regarded as the first computer programmer."}
    return httpx.Response(200, json={"query": {"pages": {"1": page}}})


def test_research_job_is_gated_by_citations_and_saved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("socket.getaddrinfo", lambda *_: [(2, 1, 6, "", ("93.184.216.34", 0))])
    job = Job(tmp_path)
    job.start([TaskSpec(id="ada", kind="research", goal="Who was Ada Lovelace?", acceptance=["cited answer"])])
    model = ScriptedModel(
        [
            say("Ada was a programmer."),  # rejected: no sources
            call("fetch_page", url=ADA),
            say(f"Ada is often regarded as the first computer programmer [1].\n\nSources:\n[1] {ADA}"),
        ]
    )
    config = Config(harness=HarnessConfig(reviewer=False))
    client = httpx.Client(transport=httpx.MockTransport(handler))

    def session(*args: Any, **kwargs: Any) -> Any:
        return run_session(*args, **kwargs, web_client=client)

    summary = run_job(job, config, model, session=session)
    assert summary.passed == ["ada"]
    assert "you have not read any source yet" in model.calls[1][-1]["content"]
    saved = (tmp_path / "research" / "ada.md").read_text()
    assert saved.startswith("# Who was Ada Lovelace?") and "[1] https://en.wikipedia.org" in saved


def test_research_format_reaches_the_model_with_guides_off(tmp_path: Path) -> None:
    spec = TaskSpec(id="ada", kind="research", goal="Who was Ada Lovelace?", acceptance=["cited answer"])
    model = ScriptedModel([say("Ada was a programmer.")])
    config = Config(harness=HarnessConfig(guides=False, checks=[], reviewer=False))
    run_session(spec, Workspace(tmp_path), config, model)
    system, task = model.calls[0]
    assert "Sources:" not in system["content"]
    assert task["content"].count("'Sources:' section listing each source as '[n] URL'") == 1


def test_the_checks_judge_before_the_reviewer(tmp_path: Path) -> None:
    (tmp_path / "harness-rules.toml").write_text('[[imports]]\nmodule = "one"\nmust_not_import = ["httpx"]\n')
    Job(tmp_path).start([CODE])
    worker = ScriptedModel(
        [
            call("write_file", path="one.py", content="import httpx\n"),
            say("done"),
            call("write_file", path="one.py", content="x = 1\n"),
            say("done now"),
        ]
    )
    reviewer = ScriptedModel([say('{"verdict": "approve"}')])
    events: list[str] = []
    config = Config(harness=HarnessConfig(checks=["imports"]))
    result = run_session(
        CODE,
        Workspace(tmp_path),
        config,
        worker,
        reviewer=reviewer,
        runner=LocalRunner(),
        emit=lambda name, data: events.append(name),
    )
    assert result.ok and "must not import httpx" in worker.calls[1][-1]["content"]
    assert events[4:6] == ["checks", "gate"] and events[-3:] == ["checks", "review", "stop"]
    task, work = reviewer.calls[0][1]["content"].split("# Submitted work")
    assert "Create the file one.py" in task and "+x = 1" in work and "done now" not in work


def test_guides_reach_the_model_the_trace_and_the_handoff_note(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("- src/: code")
    usage: Any = {"input_tokens": 9_000, "output_tokens": 0, "total_tokens": 9_000}
    model = ScriptedModel([call("list_files").model_copy(update={"usage_metadata": usage}), say("note")])
    traced: list[Any] = []
    config = Config(harness=HarnessConfig(checks=[], reviewer=False))
    run_session(
        CODE,
        Workspace(tmp_path),
        config,
        model,
        runner=LocalRunner(),
        emit=lambda name, data: traced.append(data.get("system")),
    )
    first, handoff = (sent[0]["content"] for sent in model.calls)
    assert first == handoff == traced[0] and first.endswith("# Workspace guide (AGENTS.md)\n- src/: code")


def test_the_agent_can_read_the_docs_but_not_the_harness_files(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "style.md").write_text("Use tabs.")
    (tmp_path / ".harness").mkdir()
    (tmp_path / ".harness" / "progress.md").write_text("private notes")
    (tmp_path / "AGENTS.md").symlink_to(tmp_path / ".harness" / "progress.md")
    (tmp_path / "docs" / "notes.md").symlink_to(tmp_path / ".harness" / "progress.md")
    model = ScriptedModel([call("read_doc", name="style"), call("read_doc", name="notes"), say("done")])
    config = Config(harness=HarnessConfig(checks=[], reviewer=False))
    run_session(CODE, Workspace(tmp_path), config, model, runner=LocalRunner())
    system = model.calls[0][0]["content"]
    assert "private notes" not in system and system.endswith("read_doc: style.")
    assert [m["content"] for m in model.calls[2] if m["role"] == "tool"] == [
        "Use tabs.",
        "error: no document 'notes'. Available: style",
    ]


def test_a_check_that_cannot_run_after_an_edit_is_an_error_to_read(tmp_path: Path) -> None:
    class Broken(LocalRunner):
        def run(self, argv: list[str], cwd: Path, timeout: float) -> Outcome:
            raise ToolError("could not build the sandbox image")

    model = ScriptedModel([call("write_file", path="one.py", content="x = 1\n")])
    config = Config(harness=HarnessConfig(checks=["ruff"], reviewer=False))
    run_session(CODE, Workspace(tmp_path), config, model, runner=Broken())
    assert model.calls[1][-1]["content"] == "error: could not build the sandbox image"


def test_guides_can_be_switched_off(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("- src/: code")
    model = ScriptedModel([call("read_doc", name="x"), say("done")])
    config = Config(harness=HarnessConfig(checks=[], reviewer=False, guides=False))
    run_session(CODE, Workspace(tmp_path), config, model, runner=LocalRunner())
    assert "AGENTS.md" not in model.calls[0][0]["content"]
    assert "unknown tool 'read_doc'" in model.calls[1][-1]["content"]


def test_research_guide_is_the_answer_format_not_the_code_map(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("- src/: code")
    spec = TaskSpec(id="ada", kind="research", goal="Who was Ada Lovelace?", acceptance=["cited answer"])
    model = ScriptedModel([say("Ada was a programmer.")])
    run_session(spec, Workspace(tmp_path), Config(harness=HarnessConfig(checks=[], reviewer=False)), model)
    system = model.calls[0][0]["content"]
    assert system.startswith("You are a careful researcher") and "Sources:\n[1]" in system
    assert "- src/: code" not in system
