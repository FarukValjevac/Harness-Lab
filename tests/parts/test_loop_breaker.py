import asyncio
from typing import Any

from langchain.agents import create_agent
from langchain.tools import tool
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableConfig, RunnableLambda
from langgraph.checkpoint.memory import InMemorySaver
from scripted import Events, ScriptedModel, call, say

from harness.parts import LoopBreaker, ToolErrors


@tool
def divide(a: int, b: int) -> float:
    """Divide a by b."""
    return a / b


BAD, GOOD = call("divide", a=1, b=0), call("divide", a=1, b=1)


def agent(*script: AIMessage) -> Any:
    parts: list[Any] = [LoopBreaker(), ToolErrors()]
    return create_agent(ScriptedModel(script), [divide], middleware=parts, checkpointer=InMemorySaver())


def config(events: Events) -> RunnableConfig:
    return {"configurable": {"thread_id": "1"}, "callbacks": [events]}


def warnings(messages: list[Any]) -> int:
    return sum("same failing call" in str(m.content) for m in messages)


def test_reports_every_repeat_and_starts_over_after_a_success() -> None:
    events = Events()
    result = agent(BAD, BAD, BAD, GOOD, BAD, say("done")).invoke({"messages": [HumanMessage("go")]}, config(events))
    assert events.seen == [("stuck", {"step": 2, "repeats": 2}), ("stuck", {"step": 3, "repeats": 3})]
    assert warnings(result["messages"]) == 2


def test_an_agent_that_runs_async_is_told_too() -> None:
    events = Events()
    running = agent(BAD, BAD, say("done")).ainvoke({"messages": [HumanMessage("go")]}, config(events))
    assert warnings(asyncio.run(running)["messages"]) == 1
    assert events.seen == [("stuck", {"step": 2, "repeats": 2})]


def test_does_not_replay_old_failures_on_a_reused_thread() -> None:
    reused = agent(BAD, BAD, say("first run done"), BAD, say("second run done"))
    first = reused.invoke({"messages": [HumanMessage("go")]}, config(Events()))
    assert warnings(first["messages"]) == 1

    # one single failing call: replaying the old messages would count it as a repeat
    second = reused.invoke({"messages": [HumanMessage("go again")]}, config(Events()))
    assert warnings(second["messages"]) == 1
    assert second["messages"][-1].text == "second run done"


def before_model(state: dict[str, Any]) -> dict[str, Any]:
    """What the part changes in a prepared state, inside a run because it reports events."""
    update: dict[str, Any] = RunnableLambda(lambda s: LoopBreaker().before_model(s, None)).invoke(state)  # type: ignore[arg-type, misc]
    return update


def failing(call_id: str) -> list[Any]:
    calls = [{"name": "divide", "args": {}, "id": call_id}]
    return [AIMessage("", tool_calls=calls), ToolMessage("error", tool_call_id=call_id, status="error")]


def test_rescans_when_messages_were_removed() -> None:
    # loop_scanned is past the end, as after another middleware cut the history short
    messages = [*failing("c-1"), *failing("c-2")]
    update = before_model({"messages": messages, "loop_scanned": 40, "loop_repeats": 0, "loop_last_failure": ""})
    assert warnings(update["messages"]) == 1


def test_speaks_up_after_every_further_repeat() -> None:
    messages: list[Any] = []
    state: dict[str, Any] = {}
    said = []
    for call_id in ("c-1", "c-2", "c-3"):
        messages += failing(call_id)
        state = before_model({**state, "messages": messages})
        said.append([str(m.content)[:43] for m in state.pop("messages", [])])
    assert said == [
        [],
        ["You made the same failing call 2 times in a"],
        ["You made the same failing call 3 times in a"],
    ]
