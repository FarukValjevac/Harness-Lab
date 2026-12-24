"""Tests for `examples/drop_in.py`: the example runs on a fake model, no network, no real model."""

import asyncio
import sys
from pathlib import Path
from typing import Any

from langchain.agents import create_agent
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from harness.parts import Budget, LoopBreaker, ToolErrors

sys.path.insert(0, str(Path(__file__).parent.parent / "examples"))

from drop_in import build_agent, count_words


class ScriptedChatModel(GenericFakeChatModel):
    """A fake model that accepts bound tools, so `create_agent` can use it."""

    def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
        return self


def tool_calling(text: str, call_id: str) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": "count_words", "args": {"text": text}, "id": call_id}])


def test_drop_in_agent_runs_on_a_fake_model() -> None:
    model = ScriptedChatModel(
        messages=iter(
            [
                tool_calling("the quick brown fox", "call-1"),
                AIMessage(content="That sentence has 4 words."),
            ]
        )
    )
    result = build_agent(model).invoke(
        {"messages": [{"role": "user", "content": "How many words are in 'the quick brown fox'?"}]}
    )
    assert result["messages"][-1].content == "That sentence has 4 words."
    tool_results = [m for m in result["messages"] if isinstance(m, ToolMessage)]
    assert tool_results and tool_results[0].content == "4"


def test_drop_in_agent_budget_ends_a_looping_model() -> None:
    looping = ScriptedChatModel(messages=iter(tool_calling("x", f"c-{n}") for n in range(50)))
    result = build_agent(looping).invoke({"messages": [{"role": "user", "content": "loop forever"}]})
    assert "budget" in result["messages"][-1].content.lower()


def test_drop_in_agent_tool_errors_reach_the_model() -> None:
    bad_call = AIMessage(content="", tool_calls=[{"name": "count_words", "args": {}, "id": "call-1"}])
    model = ScriptedChatModel(
        messages=iter([bad_call, AIMessage(content="The call failed; I need the text argument.")])
    )
    result = build_agent(model).invoke({"messages": [{"role": "user", "content": "count without arguments"}]})
    tool_results = [m for m in result["messages"] if isinstance(m, ToolMessage)]
    assert tool_results and tool_results[0].status == "error"
    assert result["messages"][-1].content == "The call failed; I need the text argument."


def test_drop_in_agent_tool_errors_reach_the_model_async() -> None:
    async def run() -> dict[str, Any]:
        bad_call = AIMessage(content="", tool_calls=[{"name": "count_words", "args": {}, "id": "call-1"}])
        model = ScriptedChatModel(
            messages=iter([bad_call, AIMessage(content="The call failed; I need the text argument.")])
        )
        return await build_agent(model).ainvoke({"messages": [{"role": "user", "content": "count without arguments"}]})

    result = asyncio.run(run())
    tool_results = [m for m in result["messages"] if isinstance(m, ToolMessage)]
    assert tool_results and tool_results[0].status == "error"
    assert result["messages"][-1].content == "The call failed; I need the text argument."


def test_loop_breaker_does_not_replay_old_failures_on_a_reused_thread() -> None:
    def bad(call_id: str) -> AIMessage:
        return AIMessage(content="", tool_calls=[{"name": "count_words", "args": {}, "id": call_id}])

    model = ScriptedChatModel(messages=iter([]))
    agent = create_agent(
        model,
        tools=[count_words],
        middleware=[LoopBreaker(), Budget(max_calls=10), ToolErrors()],  # type: ignore[list-item]
        checkpointer=InMemorySaver(),
    )
    config: RunnableConfig = {"configurable": {"thread_id": "thread-1"}}

    # Run 1: two identical failing calls in a row, so the loop breaker fires once, then the run ends.
    model.messages = iter([bad("c-1"), bad("c-2"), AIMessage(content="first run done")])
    first = agent.invoke({"messages": [{"role": "user", "content": "go"}]}, config=config)
    assert any("same failing call" in str(m.content) for m in first["messages"])

    # Run 2 on the same thread: one single failing call. If the loop breaker replayed the old
    # messages, this one failure would look like a repeat and fire STUCK again before any new failure.
    model.messages = iter([bad("c-3"), AIMessage(content="second run done")])
    second = agent.invoke({"messages": [{"role": "user", "content": "go again"}]}, config=config)
    new_messages = [m for m in second["messages"] if m not in first["messages"]]
    assert not any("same failing call" in str(m.content) for m in new_messages)
    assert str(second["messages"][-1].content) == "second run done"


def test_loop_breaker_rescans_when_messages_were_removed() -> None:
    failing = [
        AIMessage(content="", tool_calls=[{"name": "count_words", "args": {}, "id": "c-1"}]),
        ToolMessage(content="error", tool_call_id="c-1", status="error"),
        AIMessage(content="", tool_calls=[{"name": "count_words", "args": {}, "id": "c-2"}]),
        ToolMessage(content="error", tool_call_id="c-2", status="error"),
    ]
    # loop_scanned is past the end, as after another middleware cut the history short.
    state: Any = {"messages": failing, "loop_scanned": 40, "loop_repeats": 0, "loop_last_failure": ""}
    update = LoopBreaker().before_model(state, None)  # type: ignore[arg-type]
    assert update is not None and "same failing call" in str(update["messages"][0].content)


def test_loop_breaker_speaks_up_after_every_further_repeat() -> None:
    def failing(call_id: str) -> list[Any]:
        call = {"name": "count_words", "args": {}, "id": call_id}
        return [AIMessage("", tool_calls=[call]), ToolMessage("error", tool_call_id=call_id, status="error")]

    messages: list[Any] = []
    state: dict[str, Any] = {}
    said = []
    for call_id in ("c-1", "c-2", "c-3"):
        messages += failing(call_id)
        update = LoopBreaker().before_model({**state, "messages": messages}, None)  # type: ignore[arg-type, typeddict-item]
        assert update is not None
        said.append([str(m.content)[:43] for m in update.pop("messages", [])])
        state = update
    assert said == [
        [],
        ["You made the same failing call 2 times in a"],
        ["You made the same failing call 3 times in a"],
    ]
