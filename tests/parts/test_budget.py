import asyncio
from typing import Any

import pytest
from langchain.agents import create_agent
from langchain.tools import tool
from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from scripted import ScriptedModel, call, say

from harness.parts import Budget

GO = {"messages": [HumanMessage("go")]}
THREAD: RunnableConfig = {"configurable": {"thread_id": "1"}}


@tool
def look() -> str:
    """Look around."""
    return "nothing"


def agent(budget: Budget, *script: Any) -> tuple[Any, ScriptedModel]:
    model = ScriptedModel([*script, *[call("look")] * 20])
    return create_agent(model, [look], middleware=[budget], checkpointer=InMemorySaver()), model


def test_stops_at_the_call_cap() -> None:
    running, model = agent(Budget(3))
    result = running.invoke(GO, THREAD)
    assert (result["status"], result["reason"]) == ("max_steps", "step limit of 3 reached")
    assert len(model.calls) == 3


def test_stops_at_the_time_limit() -> None:
    ticks = iter([0.0, 0.0, 10.0, 10.1])
    running, model = agent(Budget(max_seconds=10, clock=lambda: next(ticks)))
    result = running.invoke(GO, THREAD)
    assert (result["status"], result["reason"]) == ("timeout", "time limit of 10s reached")
    assert len(model.calls) == 2


def test_stops_at_the_dollar_cap() -> None:
    model = ScriptedModel([call("look")] * 20)
    budget = Budget(max_dollars=0.5, spent=lambda: 0.25 * len(model.calls))
    result = create_agent(model, [look], middleware=[budget]).invoke({"messages": [HumanMessage("go")]})
    assert (result["status"], result["reason"]) == ("max_dollars", "dollar limit of $0.5 reached ($0.5000 spent)")
    assert len(model.calls) == 2


def test_an_unknown_cost_ends_the_run_instead_of_counting_as_free() -> None:
    model = ScriptedModel([call("look")] * 20)
    budget = Budget(max_dollars=0.5, spent=lambda: None if model.calls else 0.0)
    result = create_agent(model, [look], middleware=[budget]).invoke({"messages": [HumanMessage("go")]})
    assert (result["status"], result["reason"]) == ("max_dollars", "dollar limit of $0.5: a call has an unknown cost")
    assert len(model.calls) == 1


def test_a_dollar_cap_needs_to_know_what_was_spent() -> None:
    with pytest.raises(ValueError, match="spent"):
        Budget(max_dollars=1)


def test_an_answer_within_the_caps_is_not_an_early_end() -> None:
    running, _ = agent(Budget(1), say("done"))
    result = running.invoke(GO, THREAD)
    assert result["status"] == "" and result["messages"][-1].text == "done"


def test_every_run_on_a_thread_gets_the_whole_budget() -> None:
    running, model = agent(Budget(2))
    assert running.invoke(GO, THREAD)["status"] == "max_steps"
    assert running.invoke(GO, THREAD)["status"] == "max_steps"
    assert len(model.calls) == 4


def test_an_agent_that_runs_async_is_stopped_too() -> None:
    running, model = agent(Budget(2))
    assert asyncio.run(running.ainvoke(GO, THREAD))["status"] == "max_steps"
    assert len(model.calls) == 2
