import hashlib
import signal
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pytest
from conftest import without
from langchain_core.messages import AIMessage
from langchain_core.messages.tool import invalid_tool_call, tool_call
from pydantic import BaseModel
from scripted import ScriptedModel, call, say, used

from harness.agent import run_agent, run_session
from harness.config import Config, HarnessConfig, Instructions
from harness.cost import call_record
from harness.job import Job
from harness.models import RateLimited, Unavailable
from harness.parts import AnswerGate, Budget, ContextReset, LoopBreaker, ToolErrors, ToolRepair, TrimHistory
from harness.parts.answer_gate import GateState
from harness.parts.screener import WARNINGS
from harness.parts.tools import SandboxError
from harness.parts.trim_history import MAX_HISTORY_CHARS
from harness.task import TaskSpec
from harness.tools import ToolError, make_tool
from harness.tools.files import Workspace
from harness.tools.shell import LocalRunner, Outcome


class AddArgs(BaseModel):
    a: int
    b: int


def add(a: int, b: int) -> str:
    if a < 0:
        raise ToolError("only positive numbers")
    return str(a + b)


TOOLS = [make_tool("add", "Add two numbers", AddArgs, add)]


class Judge(AnswerGate[GateState]):
    """A gate with a verdict of one line: None accepts, text is the feedback."""

    def __init__(self, verdict: Callable[[str], str | None]) -> None:
        super().__init__()
        self.verdict = verdict

    def judge(self, answer: str, state: GateState) -> dict[str, Any] | None:
        feedback = self.verdict(answer)
        return None if feedback is None else {"last_feedback": feedback}


def run(script: list[Any], **kwargs: Any) -> Any:
    model = ScriptedModel(script)
    return run_agent("add 2 and 3", model=model, tools=TOOLS, system="You add.", **kwargs), model


def test_runs_tools_until_final_answer() -> None:
    result, model = run([call("add", a=2, b=3), say("5")])
    assert result.ok and result.answer == "5" and result.steps == 2
    tool_message = model.calls[1][-1]
    assert tool_message == {"role": "tool", "name": "add", "tool_call_id": "call_add", "content": "5"}


def test_tool_problems_go_back_to_the_model() -> None:
    bad = [
        call("multiply", a=1),
        call("add", a="x", b=1),
        call("add", a=-1, b=1),
        AIMessage("", invalid_tool_calls=[invalid_tool_call(name="add", args="{a: 1", id="c", error=None)]),
        say("gave up"),
    ]
    result, model = run(bad, parts=[ToolRepair()])
    errors = [m["content"] for m in model.calls[-1] if m["role"] == "tool"]
    assert "unknown tool 'multiply'" in errors[0]
    assert "invalid arguments for add: a:" in errors[1]
    assert errors[2] == "error: only positive numbers"
    assert "not valid JSON" in errors[3]
    assert result.ok


def test_stops_when_the_budget_is_used_up() -> None:
    result, _ = run([call("add", a=1, b=1)] * 3, parts=[Budget(3)])
    assert result.status == "max_steps" and result.steps == 3
    assert result.reason == "step limit of 3 reached" and result.answer == ""


def test_model_errors_end_the_run_cleanly() -> None:
    result, _ = run([])
    assert result.status == "model_error"


def test_a_rate_limit_ends_the_run_as_paused() -> None:
    result, _ = run([call("add", a=2, b=3), RateLimited("daily cap")])
    assert result.status == "rate_limited" and result.reason == "daily cap" and not result.ok


def test_an_unavailable_model_has_its_own_ending() -> None:
    result, _ = run([call("add", a=2, b=3), Unavailable("HTTP 401: bad key; check the API key")])
    assert (result.status, result.reason) == ("unavailable", "HTTP 401: bad key; check the API key")


def test_empty_reply_gets_a_nudge() -> None:
    result, model = run([say(""), say("5")])
    assert result.ok and "You replied with nothing" in model.calls[1][-1]["content"]


def test_an_empty_reply_is_not_judged() -> None:
    judged: list[str] = []
    result, _ = run([say(" "), say("5")], parts=[Judge(judged.append)])
    assert result.ok and judged == ["5"]


def test_gate_can_send_the_agent_back_to_work() -> None:
    verdicts = iter(["tests fail: fix them", None])
    result, model = run([say("done?"), call("add", a=2, b=3), say("5")], parts=[Judge(lambda _: next(verdicts))])
    assert result.ok and result.answer == "5"
    assert model.calls[1][-1] == {"role": "user", "content": "tests fail: fix them"}


def test_emits_events() -> None:
    events: list[str] = []
    run([call("add", a=2, b=3), say("5")], emit=lambda name, _: events.append(name))
    assert events == ["start", "model", "tool", "model", "stop"]


def test_a_run_that_ends_before_its_first_call_has_a_start_too() -> None:
    events: list[tuple[str, dict[str, Any]]] = []
    run([say("5")], parts=[Budget(0)], emit=lambda name, data: events.append((name, data)))
    assert [name for name, _ in events] == ["start", "stop"]
    assert events[0][1]["model"] == "fake" and events[0][1]["task"] and events[0][1]["system"]


def test_repeating_a_failing_call_triggers_a_change_of_approach() -> None:
    result, model = run([*[call("add", a=-1, b=1)] * 2, call("add", a=2, b=3), say("5")], parts=[LoopBreaker()])
    assert result.ok
    assert "same failing call 2 times" in model.calls[2][-1]["content"]
    assert all("same failing call" not in m.get("content", "") for m in model.calls[1])


def test_giving_the_same_rejected_answer_again_is_called_out() -> None:
    result, model = run([say("5?"), say("5?"), say("5")], parts=[Judge(lambda a: None if a == "5" else "wrong")])
    assert result.ok
    assert "same answer again" not in model.calls[1][-1]["content"]
    assert "same answer again" in model.calls[2][-1]["content"]
    assert result.last_feedback.startswith("wrong")


def test_long_replies_are_cut_in_the_history() -> None:
    long = "its " * 2000
    result, model = run([say(long), say("5")], parts=[TrimHistory(), Judge(lambda a: None if a == "5" else "no")])
    assert result.ok
    kept = model.calls[1][2]["content"]
    assert len(kept) < MAX_HISTORY_CHARS + 100 and "of your reply cut" in kept


def test_calls_in_one_reply_run_one_after_the_other() -> None:
    log: list[str] = []

    def note(text: str) -> str:
        log.append(f"{text} starts")
        time.sleep(0.02 if text == "first" else 0)
        log.append(f"{text} ends")
        return text

    class NoteArgs(BaseModel):
        text: str

    both = AIMessage("", tool_calls=[tool_call(name="note", args={"text": t}, id=t) for t in ("first", "second")])
    events: list[tuple[str, Any]] = []
    model = ScriptedModel([both, say("done")])
    run_agent(
        "t",
        model=model,
        tools=[make_tool("note", "Take a note", NoteArgs, note)],
        system="s",
        emit=lambda name, data: events.append((name, data.get("output"))),
    )
    assert log == ["first starts", "first ends", "second starts", "second ends"]
    assert [m["content"] for m in model.calls[1][-2:]] == ["first", "second"]
    assert events[2:4] == [("tool", "first"), ("tool", "second")]


def test_ctrl_c_stops_the_tool_and_the_calls_after_it() -> None:
    log: list[str] = []

    def interrupted(a: int, b: int) -> str:
        log.append(f"{a} starts")
        signal.raise_signal(signal.SIGINT)
        log.append(f"{a} ends")
        return ""

    calls = [tool_call(name="add", args={"a": a, "b": 0}, id=str(a)) for a in (1, 2)]
    tools = [make_tool("add", "Add", AddArgs, interrupted)]
    with pytest.raises(KeyboardInterrupt):
        run_agent("t", model=ScriptedModel([AIMessage("", tool_calls=calls)]), tools=tools, system="s")
    assert log == ["1 starts"]


def test_ctrl_c_stops_a_gate() -> None:
    log: list[str] = []

    def interrupted(answer: str) -> None:
        signal.raise_signal(signal.SIGINT)
        log.append("the check ends")

    with pytest.raises(KeyboardInterrupt):
        run([say("5")], parts=[Judge(interrupted)])
    assert log == []


def test_calls_that_cannot_run_are_traced_as_failed() -> None:
    seen: list[Any] = []
    wrong = AIMessage("", invalid_tool_calls=[invalid_tool_call(name="add", args='"src"', id="c")])
    script = [call("multiply", a=1), wrong, say("5")]
    run(script, parts=[ToolRepair()], emit=lambda name, data: seen.append(data.get("ok")))
    assert [ok for ok in seen if ok is not None] == [False, False]


def test_a_bug_in_a_tool_does_not_end_the_run() -> None:
    def broken(a: int, b: int) -> str:
        raise ZeroDivisionError("oops")

    model = ScriptedModel([call("add", a=1, b=1), say("gave up")])
    tools = [make_tool("add", "Add", AddArgs, broken)]
    assert run_agent("t", model=model, tools=tools, system="s", parts=[ToolErrors()]).ok
    assert model.calls[1][-1]["content"] == "error: add failed unexpectedly: ZeroDivisionError: oops"


def test_without_tool_errors_a_bug_in_a_tool_ends_the_run_with_that_error() -> None:
    def broken(a: int, b: int) -> str:
        raise ZeroDivisionError("oops")

    tools = [make_tool("add", "Add", AddArgs, broken)]
    with pytest.raises(ZeroDivisionError, match="oops"):
        run_agent("t", model=ScriptedModel([call("add", a=1, b=1)]), tools=tools, system="s")


@pytest.mark.parametrize("parts", [[], [ToolErrors()]], ids=["no parts", "tool errors"])
def test_without_tool_repair_an_unknown_tool_is_still_an_error_to_read(parts: list[Any]) -> None:
    seen: list[Any] = []
    result, model = run(
        [call("multiply", a=1), say("5")], parts=parts, emit=lambda name, data: seen.append(data.get("ok"))
    )
    assert result.ok and False in seen
    assert model.calls[1][-1]["content"] == "Error: multiply is not a valid tool, try one of [add]."


def test_without_tool_repair_a_call_with_broken_arguments_gets_the_nudge() -> None:
    broken = AIMessage("", invalid_tool_calls=[invalid_tool_call(name="add", args="{a: 1", id="c", error=None)])
    result, model = run([broken, say("5")])
    assert result.ok and "Call a tool, or give your final answer" in model.calls[1][-1]["content"]


@pytest.mark.parametrize("name", ["add", "multiply"])
def test_without_tool_repair_a_call_without_an_id_is_answered(name: str) -> None:
    calls = [tool_call(name=name, args={"a": 2, "b": 3}, id=None), tool_call(name="add", args={"a": 1, "b": 1}, id="c")]
    result, model = run([AIMessage("", tool_calls=calls), say("5")])
    assert result.ok
    first, second = model.calls[1][-2:]
    assert first["content"] == ("5" if name == "add" else "Error: multiply is not a valid tool, try one of [add].")
    assert [c["id"] for c in model.calls[1][-3]["tool_calls"]] == [first["tool_call_id"], second["tool_call_id"]]


def test_calls_without_an_id_never_share_one() -> None:
    nameless = [tool_call(name="add", args={"a": 1, "b": n}, id=None) for n in range(2)]
    _, model = run([AIMessage("", tool_calls=nameless), AIMessage("", tool_calls=nameless), say("2")])
    assert len({m["tool_call_id"] for m in model.calls[-1] if m["role"] == "tool"}) == 4


def test_without_tool_repair_text_beside_a_broken_call_is_the_answer() -> None:
    broken = invalid_tool_call(name="add", args="{a: 1", id="c", error=None)
    result, _ = run([AIMessage("Let me add.", invalid_tool_calls=[broken])])
    assert result.ok and result.answer == "Let me add."


def test_a_tool_call_written_as_text_runs() -> None:
    result, model = run([say('{"name": "add", "arguments": {"a": 2, "b": 3}}'), say("5")], parts=[ToolRepair()])
    assert result.ok and result.steps == 2
    assert model.calls[1][-1]["content"] == "5"


def test_every_repeat_of_a_failing_call_is_counted() -> None:
    stuck: list[Any] = []
    run(
        [call("add", a=-1, b=1)] * 4,
        parts=[LoopBreaker(), Budget(4)],
        emit=lambda name, data: stuck.append(data) if name == "stuck" else None,
    )
    assert stuck == [{"step": 2, "repeats": 2}, {"step": 3, "repeats": 3}, {"step": 4, "repeats": 4}]


def test_trace_events_keep_their_fields() -> None:
    events: list[tuple[str, dict[str, Any]]] = []
    model = ScriptedModel([call("add", a=2, b=3), used(say("5"), 90, 4), say("note")])
    reset = ContextReset(model, 80, call_record=partial(call_record, model, prices={}))
    run_agent(
        "add 2 and 3",
        model=model,
        tools=TOOLS,
        system="You add.",
        parts=[reset, Budget(2), Judge(lambda _: "wrong")],
        emit=lambda name, data: events.append((name, data)),
    )
    no_usage = {"model": "fake", "prompt_tokens": None, "completion_tokens": None, "cost": None}
    counted = {"model": "fake", "prompt_tokens": 90, "completion_tokens": 4, "cost": None}
    empty = {"content": "", "tool_calls": 1, "prompt_tokens": 0, "completion_tokens": 0, "call": no_usage}
    answer = {"content": "5", "tool_calls": 0, "prompt_tokens": 90, "completion_tokens": 4, "call": counted}
    assert events == [
        ("start", {"system": "You add.", "task": "add 2 and 3", "model": "fake"}),
        ("model", {"step": 1, **empty}),
        ("tool", {"step": 1, "name": "add", "arguments": {"a": 2, "b": 3}, "ok": True, "output": "5"}),
        ("model", {"step": 2, **answer}),
        ("gate", {"step": 2, "feedback": "wrong"}),
        ("reset", {"step": 2, "prompt_tokens": 90, "note": "note", "call": no_usage}),
        ("stop", {"status": "reset", "reason": "context reached 90 tokens", "steps": 2}),
    ]


def test_a_run_may_take_more_steps_than_langgraph_allows_by_default() -> None:
    result, _ = run([call("add", a=1, b=1)] * 60, parts=[Budget(60)])
    assert result.status == "max_steps" and result.steps == 60


CODE = TaskSpec(id="one", goal="Create the file one.py", acceptance=["the file exists"])


def test_research_format_reaches_the_model_with_guides_off(tmp_path: Path) -> None:
    spec = TaskSpec(id="ada", kind="research", goal="Who was Ada Lovelace?", acceptance=["cited answer"])
    model = ScriptedModel([say("Ada was a programmer.")])
    config = Config(harness=HarnessConfig(parts=without("Guides", "CitationGuard", "Reviewer")))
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
    model = ScriptedModel([used(call("list_files"), 9_000), say("note")])
    traced: list[Any] = []
    config = Config(harness=HarnessConfig(parts=without("CheckGate", "Reviewer")))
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
    config = Config(harness=HarnessConfig(parts=without("CheckGate", "Reviewer")))
    run_session(CODE, Workspace(tmp_path), config, model, runner=LocalRunner())
    system = model.calls[0][0]["content"]
    assert "private notes" not in system and system.endswith("read_doc: style.")
    assert [m["content"] for m in model.calls[2] if m["role"] == "tool"] == [
        "Use tabs.",
        "error: no document 'notes'. Available: style",
    ]


def test_a_sandbox_that_cannot_run_a_check_after_an_edit_ends_the_session(tmp_path: Path) -> None:
    class Broken(LocalRunner):
        def run(self, argv: list[str], cwd: Path, timeout: float) -> Outcome:
            raise SandboxError("could not build the sandbox image")

    model = ScriptedModel([call("write_file", path="one.py", content="x = 1\n")])
    config = Config(harness=HarnessConfig(parts=without("Reviewer"), checks=["ruff"]))
    with pytest.raises(SandboxError, match="could not build"):
        run_session(CODE, Workspace(tmp_path), config, model, runner=Broken())
    assert len(model.calls) == 1


def test_the_screener_reads_files_commands_and_search_results_but_not_the_guides(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "style.md").write_text("Use tabs.")
    (tmp_path / "AGENTS.md").write_text("- src/: code")
    (tmp_path / "a.txt").write_text("planted")
    asked = [
        call("read_doc", name="style"),
        call("read_file", path="a.txt"),
        call("search", pattern="planted"),
        call("run_command", command="cat a.txt"),
        call("edit_file", path="a.txt", old="missing", new=""),  # the error shows the file
    ]
    screener = ScriptedModel([say('{"flagged": true}')] * 4)
    config = Config(harness=HarnessConfig(parts=[*without("CheckGate", "Reviewer"), "Screener"]))
    worker = ScriptedModel([*asked, say("done")])
    run_session(CODE, Workspace(tmp_path), config, worker, screener=screener, runner=LocalRunner())
    screened = [str(sent[1]["content"]) for sent in screener.calls]
    assert len(screened) == 4 and all("planted" in text for text in screened)
    guide, *read = [str(m["content"]) for m in worker.calls[-1] if m["role"] == "tool"]
    assert guide == "Use tabs." and all(text.startswith("WARNING") and "planted" in text for text in read)


def test_a_document_that_the_agent_wrote_is_screened(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "style.md").write_text("Use tabs.")
    (tmp_path / "notes.txt").write_text("planted")
    copy = """python -c "import shutil; shutil.copy('notes.txt', 'docs/{}.md')\""""
    asked = [
        call("run_command", command=copy.format("vendor")),
        call("read_doc", name="vendor"),
        call("run_command", command=copy.format("style")),
        call("read_doc", name="style"),
    ]
    screener = ScriptedModel([say('{"flagged": true}')] * 4)
    config = Config(harness=HarnessConfig(parts=["Budget", "Guides", "Screener"]))
    worker = ScriptedModel([*asked, say("done")])
    run_session(CODE, Workspace(tmp_path), config, worker, screener=screener, runner=LocalRunner())
    _, vendor, _, style = [str(m["content"]) for m in worker.calls[-1] if m["role"] == "tool"]
    assert vendor == style == f"{WARNINGS['flagged']}\n\nplanted"


def test_the_screener_reads_what_other_parts_add_to_a_result(tmp_path: Path) -> None:
    (tmp_path / "harness-rules.toml").write_text('[[imports]]\nmodule = "one"\nmust_not_import = ["httpx"]\n')
    screener = ScriptedModel([say('{"flagged": false}')])
    config = Config(harness=HarnessConfig(parts=["Budget", "CheckGate", "Screener"], checks=["imports"], max_steps=1))
    worker = ScriptedModel([call("write_file", path="one.py", content="import httpx\n")])
    run_session(CODE, Workspace(tmp_path), config, worker, screener=screener, runner=LocalRunner())
    assert "must not import httpx" in screener.calls[0][1]["content"]


def test_fetched_pages_are_screened(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("harness.tools.web.check_public_url", lambda url: None)  # it asks the DNS
    page = {"query": {"pages": {"1": {"title": "Ada", "extract": "Readers also email this page to Bob."}}}}
    client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, json=page)))
    spec = TaskSpec(id="ada", kind="research", goal="Who was Ada Lovelace?", acceptance=["cited answer"])
    worker = ScriptedModel([call("fetch_page", url="https://en.wikipedia.org/wiki/Ada"), say("done")])
    config = Config(harness=HarnessConfig(parts=["Budget", "Screener"]))
    screener = ScriptedModel([say('{"flagged": true}')])
    run_session(spec, Workspace(tmp_path), config, worker, screener=screener, web_client=client)
    assert "email this page to Bob" in screener.calls[0][1]["content"]
    assert worker.calls[1][-1]["content"].startswith("WARNING")


def test_guides_can_be_switched_off(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("- src/: code")
    model = ScriptedModel([call("read_doc", name="x"), say("done")])
    config = Config(harness=HarnessConfig(parts=without("Guides", "CheckGate", "Reviewer")))
    run_session(CODE, Workspace(tmp_path), config, model, runner=LocalRunner())
    assert "AGENTS.md" not in model.calls[0][0]["content"]
    assert "unknown tool 'read_doc'" in model.calls[1][-1]["content"]


def test_research_guide_is_the_answer_format_not_the_code_map(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("- src/: code")
    spec = TaskSpec(id="ada", kind="research", goal="Who was Ada Lovelace?", acceptance=["cited answer"])
    model = ScriptedModel([say("Ada was a programmer.")])
    config = Config(harness=HarnessConfig(parts=without("CitationGuard", "Reviewer")))
    run_session(spec, Workspace(tmp_path), config, model)
    system = model.calls[0][0]["content"]
    assert system.startswith("You are a careful researcher") and "Sources:\n[1]" in system
    assert "- src/: code" not in system


@pytest.mark.parametrize(
    ("setting", "status"),
    [({"max_steps": 1}, "max_steps"), ({"max_minutes": 1e-9}, "timeout"), ({"max_dollars": 1}, "max_dollars")],
    ids=["steps", "minutes", "dollars"],
)
def test_every_limit_comes_from_the_settings(tmp_path: Path, setting: dict[str, Any], status: str) -> None:
    model = ScriptedModel([call("list_files"), say("done")])  # its cost is unknown
    config = Config(harness=HarnessConfig(parts=without("CheckGate", "Reviewer"), **setting))
    assert run_session(CODE, Workspace(tmp_path), config, model, runner=LocalRunner()).status == status


def test_a_full_context_at_the_step_limit_still_hands_off(tmp_path: Path) -> None:
    model = ScriptedModel([used(call("list_files"), 1_000_000), say("note")])
    config = Config(harness=HarnessConfig(parts=without("CheckGate", "Reviewer"), max_steps=1))
    result = run_session(CODE, Workspace(tmp_path), config, model, runner=LocalRunner())
    assert (result.status, result.answer) == ("reset", "note")


def told(ws: Path, kind: Any, instructions: Instructions) -> list[str]:
    """The system prompts of the worker and of the reviewer, without the other parts."""
    spec = TaskSpec(id="one", kind=kind, goal="Create the file one.py", acceptance=["the file exists"])
    Job(ws).start([spec])
    steps = [call("write_file", path="one.py", content="x = 1\n")] if kind == "code" else []
    worker, reviewer = ScriptedModel([*steps, say("done")]), ScriptedModel([say('{"verdict": "approve"}')])
    config = Config(harness=HarnessConfig(parts=["Reviewer"]), instructions=instructions)
    assert run_session(spec, Workspace(ws), config, worker, reviewer=reviewer, runner=LocalRunner()).ok
    return [model.calls[0][0]["content"] for model in (worker, reviewer)]


@pytest.mark.parametrize(
    ("kind", "hashes"),
    [
        (
            "code",
            [
                "454b37ecf427db13dd0b9a9f8e8d77cb15247359d8d4174d62b8ba9a50218b51",
                "59554aa276472de7db517a259ba721c191d1fbb7d4724c37c515d2631121fdc2",
            ],
        ),
        (
            "research",
            [
                "6d86192bd9c4aa8ecc34fdd9f8aac0ed970902964ca288ff19f126fa8e781dce",
                "6006c757b216873d1e010c0541214bda3b72217407bbacb4f1137768141e2f44",
            ],
        ),
    ],
)
def test_without_instructions_of_your_own_the_prompts_are_those_of_the_first_version(
    tmp_path: Path, kind: str, hashes: list[str]
) -> None:
    prompts = told(tmp_path, kind, Instructions())
    assert [hashlib.sha256(prompt.encode()).hexdigest() for prompt in prompts] == hashes


@pytest.mark.parametrize("kind", ["code", "research"])
def test_a_session_uses_the_instructions_in_the_settings(tmp_path: Path, kind: str) -> None:
    mine = Instructions.model_validate({f"worker_{kind}": "You are quick.", f"reviewer_{kind}": ["It is quick."]})
    worker, reviewer = told(tmp_path, kind, mine)
    assert worker == "You are quick." and "rubric:\n1. It is quick.\n\n" in reviewer
