from typing import Any

from pydantic import BaseModel

from harness.agent import Limits, run_agent
from harness.model import FakeModel, RateLimited, Reply, ToolCall, call, say
from harness.tools import Tool, Toolbox, ToolError


class AddArgs(BaseModel):
    a: int
    b: int


def add(args: AddArgs) -> str:
    if args.a < 0:
        raise ToolError("only positive numbers")
    return str(args.a + args.b)


TOOLS = Toolbox([Tool("add", "Add two numbers", AddArgs, add)])


def run(script: list[Any], **kwargs: Any) -> Any:
    model = FakeModel(script)
    return run_agent("add 2 and 3", model=model, tools=TOOLS, system="You add.", **kwargs), model


def test_runs_tools_until_final_answer() -> None:
    result, model = run([call("add", a=2, b=3), say("5")])
    assert result.ok and result.answer == "5" and result.steps == 2
    tool_message = model.calls[1][-1]
    assert tool_message == {"role": "tool", "tool_call_id": "call_add", "content": "5"}


def test_tool_problems_go_back_to_the_model() -> None:
    bad = [
        call("multiply", a=1),
        call("add", a="x", b=1),
        call("add", a=-1, b=1),
        Reply(tool_calls=[ToolCall("c", "add", {}, error="arguments are not valid JSON")]),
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
    def limited(_: Any) -> Reply:
        raise RateLimited("daily cap")

    result, _ = run([call("add", a=2, b=3), limited])
    assert result.status == "rate_limited" and result.reason == "daily cap" and not result.ok


def test_empty_reply_gets_a_nudge() -> None:
    result, model = run([say(""), say("5")])
    assert result.ok and "You replied with nothing" in model.calls[1][-1]["content"]


def test_gate_can_send_the_agent_back_to_work() -> None:
    verdicts = iter(["tests fail: fix them", None])
    result, model = run([say("done?"), call("add", a=2, b=3), say("5")], gate=lambda _: next(verdicts))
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
    result, model = run([say("5?"), say("5?"), say("5")], gate=lambda a: None if a == "5" else "wrong")
    assert result.ok
    assert "same answer again" not in model.calls[1][-1]["content"]
    assert "same answer again" in model.calls[2][-1]["content"]
    assert result.last_feedback.startswith("wrong")


def test_long_replies_are_cut_in_the_history() -> None:
    from harness.agent import MAX_HISTORY_CHARS

    long = "its " * 2000
    result, model = run([say(long), say("5")], gate=lambda a: None if a == "5" else "no")
    assert result.ok
    kept = model.calls[1][2]["content"]
    assert len(kept) < MAX_HISTORY_CHARS + 100 and "of your reply cut" in kept
