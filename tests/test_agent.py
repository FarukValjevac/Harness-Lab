import signal
import time
from collections.abc import Callable
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from langchain_core.messages.tool import invalid_tool_call, tool_call
from pydantic import BaseModel
from scripted import ScriptedModel, call, say

from harness.agent import Limits, run_agent
from harness.models import RateLimited
from harness.parts import AnswerGate
from harness.parts.answer_gate import GateState
from harness.tools import ToolError, make_tool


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
    result, model = run(bad)
    errors = [m["content"] for m in model.calls[-1] if m["role"] == "tool"]
    assert "unknown tool 'multiply'" in errors[0]
    assert "invalid arguments for add: a:" in errors[1]
    assert errors[2] == "error: only positive numbers"
    assert "not valid JSON" in errors[3]
    assert result.ok


def test_stops_at_step_limit() -> None:
    result, _ = run([call("add", a=1, b=1)] * 3, limits=Limits(max_steps=3))
    assert result.status == "max_steps" and result.steps == 3


def test_stops_at_time_limit() -> None:
    ticks = iter([0.0, 0.0, 100.0])
    result, _ = run([call("add", a=1, b=1)] * 5, limits=Limits(max_seconds=10), clock=lambda: next(ticks))
    assert result.status == "timeout" and "time limit" in result.reason


def test_model_errors_end_the_run_cleanly() -> None:
    result, _ = run([])
    assert result.status == "model_error"


def test_a_rate_limit_ends_the_run_as_paused() -> None:
    result, _ = run([call("add", a=2, b=3), RateLimited("daily cap")])
    assert result.status == "rate_limited" and result.reason == "daily cap" and not result.ok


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


def test_repeating_a_failing_call_triggers_a_change_of_approach() -> None:
    result, model = run([call("add", a=-1, b=1), call("add", a=-1, b=1), call("add", a=2, b=3), say("5")])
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
    from harness.agent import MAX_HISTORY_CHARS

    long = "its " * 2000
    result, model = run([say(long), say("5")], parts=[Judge(lambda a: None if a == "5" else "no")])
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
    run([call("multiply", a=1), wrong, say("5")], emit=lambda name, data: seen.append(data.get("ok")))
    assert [ok for ok in seen if ok is not None] == [False, False]


def test_a_bug_in_a_tool_does_not_end_the_run() -> None:
    def broken(a: int, b: int) -> str:
        raise ZeroDivisionError("oops")

    model = ScriptedModel([call("add", a=1, b=1), say("gave up")])
    tools = [make_tool("add", "Add", AddArgs, broken)]
    assert run_agent("t", model=model, tools=tools, system="s").ok
    assert model.calls[1][-1]["content"] == "error: add failed unexpectedly: ZeroDivisionError: oops"


def test_a_tool_call_written_as_text_runs() -> None:
    result, model = run([say('{"name": "add", "arguments": {"a": 2, "b": 3}}'), say("5")])
    assert result.ok and result.steps == 2
    assert model.calls[1][-1]["content"] == "5"


def test_every_repeat_of_a_failing_call_is_counted() -> None:
    stuck: list[Any] = []
    run(
        [call("add", a=-1, b=1)] * 4,
        limits=Limits(max_steps=4),
        emit=lambda name, data: stuck.append(data) if name == "stuck" else None,
    )
    assert stuck == [{"step": 2, "repeats": 2}, {"step": 3, "repeats": 3}, {"step": 4, "repeats": 4}]


def test_trace_events_keep_their_fields() -> None:
    events: list[tuple[str, dict[str, Any]]] = []
    usage: Any = {"input_tokens": 90, "output_tokens": 4, "total_tokens": 94}
    last = say("5").model_copy(update={"usage_metadata": usage})
    run(
        [call("add", a=2, b=3), last, say("note")],
        limits=Limits(max_steps=2, reset_at_tokens=80),
        parts=[Judge(lambda _: "wrong")],
        emit=lambda name, data: events.append((name, data)),
    )
    no_usage = {"model": "fake", "prompt_tokens": None, "completion_tokens": None, "cost": None}
    used = {"model": "fake", "prompt_tokens": 90, "completion_tokens": 4, "cost": None}
    empty = {"content": "", "tool_calls": 1, "prompt_tokens": 0, "completion_tokens": 0, "call": no_usage}
    answer = {"content": "5", "tool_calls": 0, "prompt_tokens": 90, "completion_tokens": 4, "call": used}
    assert events == [
        ("start", {"system": "You add.", "task": "add 2 and 3", "model": "fake"}),
        ("model", {"step": 1, **empty}),
        ("tool", {"step": 1, "name": "add", "arguments": {"a": 2, "b": 3}, "ok": True, "output": "5"}),
        ("model", {"step": 2, **answer}),
        ("gate", {"step": 2, "feedback": "wrong"}),
        ("reset", {"step": 2, "prompt_tokens": 90, "note": "note", "call": no_usage}),
        ("stop", {"status": "reset", "reason": "context reached 90 tokens", "steps": 2}),
    ]


def test_a_failed_handoff_note_still_resets() -> None:
    usage: Any = {"input_tokens": 90, "output_tokens": 0, "total_tokens": 90}
    full = call("add", a=2, b=3).model_copy(update={"usage_metadata": usage})
    result, _ = run([full], limits=Limits(reset_at_tokens=80))
    assert result.status == "reset" and result.answer.startswith("(no handoff note: ")


def test_a_run_may_take_more_steps_than_langgraph_allows_by_default() -> None:
    result, _ = run([call("add", a=1, b=1)] * 60, limits=Limits(max_steps=60))
    assert result.status == "max_steps" and result.steps == 60
