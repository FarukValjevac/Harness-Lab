import asyncio
import threading
from typing import Any

from langchain.agents import create_agent
from langchain.tools import tool
from langchain_core.exceptions import ModelError
from langchain_core.messages import HumanMessage
from scripted import Events, ScriptedModel, Step, call, say, used

from harness.parts import ContextReset, Guides
from harness.parts.context_reset import HANDOFF

GO: Any = {"messages": [HumanMessage("go")]}


@tool
def look() -> str:
    """Look around."""
    return "nothing"


def agent(*script: Step, system: str | None = "Be brief.") -> tuple[Any, ScriptedModel]:
    model = ScriptedModel(script)
    reset = ContextReset(model, 80, call_record=lambda reply: {"text": reply.text})
    parts: list[Any] = [Guides(text="Ask first."), reset]
    return create_agent(model, [look], system_prompt=system, middleware=parts), model


def test_ends_the_run_with_a_note_once_the_prompt_is_too_long() -> None:
    events = Events()
    running, _ = agent(used(call("look"), 79), used(call("look"), 80), say(" half done "))
    result = running.invoke(GO, {"callbacks": [events]})
    assert (result["status"], result["answer"]) == ("reset", "half done")
    assert result["reason"] == "context reached 80 tokens"
    called = {"text": " half done "}
    assert events.seen == [("reset", {"step": 2, "prompt_tokens": 80, "note": "half done", "call": called})]


def test_the_note_is_asked_with_the_prompt_and_the_history_the_model_had() -> None:
    long = say("word " * 1_000).model_copy(update={"tool_calls": call("look").tool_calls})
    running, model = agent(used(long, 90), say("note"))
    running.invoke(GO)
    first, asked = model.calls
    assert asked[0] == first[0] == {"role": "system", "content": "Be brief.\n\nAsk first."}
    assert [m["role"] for m in asked] == ["system", "user", "assistant", "tool", "user"]
    assert "characters of your reply cut" in asked[2]["content"]
    assert asked[-1]["content"] == HANDOFF


def test_a_final_answer_is_not_reset() -> None:
    running, model = agent(used(say("done"), 90))
    result = running.invoke(GO)
    assert result["status"] == "" and result["messages"][-1].text == "done" and len(model.calls) == 1


def test_a_failed_note_still_resets() -> None:
    running, _ = agent(used(call("look"), 90), ModelError("down"))
    result = running.invoke(GO)
    assert (result["status"], result["answer"]) == ("reset", "(no handoff note: down)")


def test_works_without_a_system_prompt() -> None:
    model = ScriptedModel([used(call("look"), 90), say("note")])
    parts: list[Any] = [ContextReset(model, 80)]
    create_agent(model, [look], middleware=parts).invoke(GO)
    assert model.calls[1][0]["role"] == "user"


def test_the_note_is_not_written_on_the_event_loop() -> None:
    threads: list[threading.Thread] = []

    class Noted(ScriptedModel):
        def _generate(self, *args: Any, **kwargs: Any) -> Any:
            threads.append(threading.current_thread())
            return super()._generate(*args, **kwargs)

    writer = Noted([say("note")])  # type: ignore[call-arg, arg-type]
    worker = ScriptedModel([used(call("look"), 90)])
    parts: list[Any] = [Guides(text="Ask first."), ContextReset(writer, 80)]
    result = asyncio.run(create_agent(worker, [look], middleware=parts).ainvoke(GO))
    assert (result["status"], result["answer"]) == ("reset", "note")
    assert writer.calls[0][0]["content"] == "Ask first."
    assert threads and threading.main_thread() not in threads
