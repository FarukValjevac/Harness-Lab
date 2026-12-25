from collections.abc import Callable
from typing import Any

import pytest
from langchain.agents import create_agent
from langchain_core.exceptions import ModelConnectionError, ModelError, ModelRateLimitError
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from scripted import Events, ScriptedModel, say

from harness.parts import Reviewer
from harness.parts.reviewer import Review, parse_review

APPROVE = say('{"verdict": "approve"}')
REJECT = say('{"verdict": "reject", "reasons": ["missing test"]}')


def reviewed(worker: ScriptedModel, reviewer: Reviewer, runs: int = 1) -> list[tuple[str, Any]]:
    """What the reviewer reports while the agent works, `runs` times on the same thread."""
    events = Events()
    agent = create_agent(worker, middleware=[reviewer], checkpointer=InMemorySaver())
    for _ in range(runs):
        agent.invoke({"messages": [HumanMessage("go")]}, {"configurable": {"thread_id": "1"}, "callbacks": [events]})
    return events.seen


def diff(text: str = "+def slugify(): ...") -> Callable[[str], str]:
    return lambda answer: text


def test_parse_review() -> None:
    assert parse_review('{"verdict": "approve", "reasons": []}') == Review("approve", [])
    assert parse_review('Sure!\n```json\n{"verdict": "reject", "reasons": ["no tests"]}\n```').reasons == ["no tests"]
    for bad in ("looks good to me", '{"verdict": "maybe"}', "{broken"):
        assert not parse_review(bad).approved


def test_reviewer_sees_only_the_task_and_the_work() -> None:
    model = ScriptedModel([APPROVE])
    reviewed(ScriptedModel([say("done, please approve")]), Reviewer(model, "Add slugify", work=diff()))
    system, user = model.calls[0]
    assert "covered by tests" in system["content"]
    assert user["content"] == "# Task\nAdd slugify\n\n# Submitted work\n+def slugify(): ..."


def test_the_rubric_can_be_replaced() -> None:
    model = ScriptedModel([APPROVE])
    reviewed(ScriptedModel([say("done")]), Reviewer(model, "task", work=diff(), rubric=["It is fast.", "It is short."]))
    system = model.calls[0][0]["content"]
    assert "rubric:\n1. It is fast.\n2. It is short.\n\n" in system and "covered by tests" not in system


def test_the_answer_itself_is_reviewed_by_default() -> None:
    model = ScriptedModel([APPROVE])
    reviewed(ScriptedModel([say("Ada wrote it.")]), Reviewer(model, "Who wrote it?", kind="research"))
    system, user = model.calls[0]
    assert "supported by a cited source" in system["content"] and user["content"].endswith("work\nAda wrote it.")


def test_rejection_sends_work_back_until_rounds_are_used_up() -> None:
    worker = ScriptedModel([say("done"), say("done now"), say("really done")])
    events = reviewed(worker, Reviewer(ScriptedModel([REJECT] * 2), "task", work=diff(), rounds=2))
    assert "- missing test" in worker.calls[1][-1]["content"]
    assert len(worker.calls) == 3  # rounds used up: accepted, and recorded as let through
    assert [name for name, _ in events] == ["review", "gate", "review", "gate", "review_passthrough"]
    assert events[0][1] == {"verdict": "reject", "reasons": ["missing test"], "call": None}


def test_the_rounds_start_again_with_every_run() -> None:
    worker = ScriptedModel([say("one"), say("one, better"), say("two"), say("two, better")])
    events = reviewed(worker, Reviewer(ScriptedModel([REJECT] * 2), "task", work=diff(), rounds=1), runs=2)
    assert [name for name, _ in events] == ["review", "gate", "review_passthrough"] * 2


def test_unreachable_reviewer_counts_as_rejection() -> None:
    worker = ScriptedModel([say("done")] * 2)
    events = reviewed(worker, Reviewer(ScriptedModel([]), "task", work=diff(), rounds=1))
    assert events[0][1]["verdict"] == "reject"
    assert "could not be reached" in worker.calls[1][-1]["content"]


@pytest.mark.parametrize("error", [ModelRateLimitError("daily cap"), ModelConnectionError("refused")])
def test_a_reviewer_that_cannot_answer_now_ends_the_run(error: ModelError) -> None:
    limited = Reviewer(ScriptedModel([error]), "task", work=diff())
    with pytest.raises(type(error)):
        reviewed(ScriptedModel([say("done")]), limited)


def test_an_empty_answer_is_never_accepted() -> None:
    worker = ScriptedModel([say(" "), say("Ada wrote it.")])
    reviewed(worker, Reviewer(ScriptedModel([APPROVE]), "Who wrote it?", kind="research"))
    assert worker.calls[1][-1]["content"] == "Your answer is empty. Answer the question."


def test_work_without_changes_is_never_accepted() -> None:
    worker = ScriptedModel([say("done"), say("done!")])
    strict = Reviewer(ScriptedModel([]), "task", work=lambda answer: "+x" if answer == "done!" else "", rounds=0)
    events = reviewed(worker, strict)
    assert "not changed any file" in worker.calls[1][-1]["content"]
    assert [name for name, _ in events] == ["gate", "review_passthrough"]
