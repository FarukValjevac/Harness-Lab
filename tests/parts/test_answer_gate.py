import asyncio
import time
from typing import Any

from langchain.agents import create_agent
from langchain_core.messages import HumanMessage
from scripted import ScriptedModel, say

from harness.parts import AnswerGate
from harness.parts.answer_gate import GateState


class Wants(AnswerGate[GateState]):
    """Accepts answers that contain a word."""

    def __init__(self, word: str, asked: list[str]) -> None:
        super().__init__()
        self.word = word
        self.asked = asked

    @property
    def name(self) -> str:
        return f"wants {self.word}"

    def judge(self, answer: str, state: GateState) -> dict[str, Any] | None:
        self.asked.append(self.word)
        return None if self.word in answer else {"last_feedback": f"say {self.word}"}


def run(*answers: str) -> tuple[dict[str, Any], ScriptedModel, list[str]]:
    asked: list[str] = []
    model = ScriptedModel([say(a) for a in answers])
    agent = create_agent(model, middleware=[Wants("expensive", asked), Wants("cheap", asked)])
    return agent.invoke({"messages": [HumanMessage("go")]}), model, asked


def test_the_last_gate_judges_first_and_the_first_objection_wins() -> None:
    result, model, asked = run("hello", "cheap", "cheap and expensive")
    assert asked == ["cheap", "cheap", "expensive", "cheap", "expensive"]
    assert [m[-1]["content"] for m in model.calls] == ["go", "say cheap", "say expensive"]
    assert result["last_feedback"] == "say expensive"


def test_a_rejected_answer_that_comes_again_is_called_out() -> None:
    result, model, _ = run("cheap", "cheap", "cheap and expensive")
    assert "same answer again" not in model.calls[1][-1]["content"]
    assert model.calls[2][-1]["content"].startswith("say expensive\n\nYou gave the same answer again")
    assert "same answer again" in result["last_feedback"]


class Slow(AnswerGate[GateState]):
    def judge(self, answer: str, state: GateState) -> dict[str, Any] | None:
        time.sleep(0.5)
        return None


def test_a_slow_gate_does_not_hold_up_an_async_program() -> None:
    async def longest_pause() -> float:
        agent = create_agent(ScriptedModel([say("done")]), middleware=[Slow()])
        running = asyncio.ensure_future(agent.ainvoke({"messages": [HumanMessage("go")]}))
        longest, last = 0.0, time.monotonic()
        while not running.done():
            await asyncio.sleep(0.01)
            longest, last = max(longest, time.monotonic() - last), time.monotonic()
        return longest

    assert asyncio.run(longest_pause()) < 0.4
