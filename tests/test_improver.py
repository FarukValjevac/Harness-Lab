import ast
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from langchain_core.messages.tool import tool_call
from langchain_core.tools import StructuredTool
from scripted import ScriptedModel, say

from harness.config import ModelConfig
from harness.improver import PAGE_CHARS, Averages, Study, failed_run, improver, improver_tools, instructions
from harness.models import chat_model

SOURCE = Path(__file__).parent.parent / "src/harness"
STUDY = Study(
    version="v001",
    settings="max_steps = 25\n",
    rules="# The rules\n",
    limits="Objectives: pass_rate 0.6",
    scores="- roman: failed\n- chunk: passed\n",
    held_out=Averages(pass_rate=0.25, judge_score=None, dollars_per_task=0.013, minutes_per_task=2.0),
    failed={"roman-1": "Failed: 2 tests"},
)


def tools(study: Study = STUDY) -> dict[str, StructuredTool]:
    def answer(**arguments: Any) -> str:
        return f"the round got {arguments}"

    found = improver_tools(study, answer, lambda: "kept", answer, answer)
    return {tool.name: tool for tool in found}


def test_the_improver_has_these_five_tools() -> None:
    names = ["read_results", "propose_change", "run_evaluation", "propose_recipe", "nothing_to_propose"]
    assert list(tools()) == names


def test_held_out_scores_come_as_averages_only() -> None:
    text = tools()["read_results"].invoke({"about": "scores"})
    held_out = text.split("Held-out tasks, averages only:\n")[1].split("\n\n")[0]
    assert held_out == ("- pass_rate: 0.25\n- judge_score: unknown\n- dollars_per_task: 0.013\n- minutes_per_task: 2")
    assert "roman: failed" in text and "Failed runs: roman-1" in text and "Objectives" in text


def test_it_reads_failed_runs_the_version_and_earlier_rounds() -> None:
    read = tools()["read_results"]
    assert read.invoke({"about": "failed_run", "run": "roman-1"}) == "Failed: 2 tests"
    assert read.invoke({"about": "failed_run", "run": "x"}) == "error: there is no failed run 'x'; there are: roman-1"
    version = read.invoke({"about": "version"})
    assert "max_steps = 25" in version and "# The rules" in version
    assert read.invoke({"about": "earlier_rounds"}) == "no earlier rounds"
    assert read.invoke({"about": "graders"}).startswith("error: invalid arguments for read_results: about")


def test_a_long_text_is_read_in_pages() -> None:
    long = Study("v", "", "", "", "", STUDY.held_out, failed={"r": "a" * PAGE_CHARS + "b" * 5})
    read = tools(long)["read_results"]
    first = read.invoke({"about": "failed_run", "run": "r"})
    assert first == "a" * PAGE_CHARS + f"\n… 5 more characters: read on with start={PAGE_CHARS}"
    assert read.invoke({"about": "failed_run", "run": "r", "start": PAGE_CHARS}) == "bbbbb"
    past = read.invoke({"about": "failed_run", "run": "r", "start": PAGE_CHARS + 5})
    assert past == f"error: the text has only {PAGE_CHARS + 5} characters"


def test_a_proposal_needs_its_reason() -> None:
    propose = tools()["propose_change"]
    change = {"changed": "More steps for the worker.", "why": "Two runs ended early.", "harness_toml": "x"}
    assert propose.invoke(change) == f"the round got {change | {'agents_md': ''}}"
    assert "why: Field required" in propose.invoke({"changed": "More steps for the worker."})
    assert "give the new text of harness_toml or agents_md" in propose.invoke(change | {"harness_toml": " "})


def test_ending_the_round_needs_a_reason() -> None:
    end = tools()["nothing_to_propose"]
    assert end.invoke({}) == "error: invalid arguments for nothing_to_propose: why: Field required"
    for blank in ("", " " * 20):
        assert "why: String should have at least 10 characters" in end.invoke({"why": blank})


def test_the_recipe_is_wrapped_in_the_goal() -> None:
    text = instructions("# Recipe 1\nCount the failures.")
    assert text.endswith("# Recipe 1\nCount the failures.") and text.startswith("You improve the harness")


@pytest.mark.parametrize("provider", ["ollama", "anthropic"])
def test_the_provider_is_asked_for_one_call(provider: str) -> None:
    config = ModelConfig.model_validate({"provider": provider, "model": "m"})
    model = chat_model(config, env={"ANTHROPIC_API_KEY": "none"})
    sent = improver(model, list(tools().values())).first.kwargs  # type: ignore[attr-defined]
    choice = sent.get("tool_choice") or {}
    assert sent.get("parallel_tool_calls") is False or choice.get("disable_parallel_tool_use") is True


def test_a_reply_never_holds_two_calls() -> None:
    """Whatever the server does: Ollama does not know the setting."""
    two = AIMessage(
        [{"type": "text", "text": "Both."}, {"type": "tool_use", "id": "1"}, {"type": "tool_use", "id": "2"}],
        tool_calls=[tool_call(name="propose_change", args={"n": n}, id=str(n)) for n in (1, 2)],
    )
    reply = improver(ScriptedModel([two, say("text")]), list(tools().values())).invoke("go")
    assert [call["args"] for call in reply.tool_calls] == [{"n": 1}]
    assert [block.get("id") for block in reply.content] == [None, "1"]


def test_a_failed_run_is_told_step_by_step() -> None:
    records: list[dict[str, Any]] = [
        {"event": "run", "model": "m"},
        {
            "event": "tool",
            "time": "t",
            "elapsed_s": 1,
            "arguments": {"content": "x" * 900},
            "ok": False,
            "output": "error: no",
        },
        {"event": "stop", "status": "max_steps", "reason": "", "call": {"cost": 1}},
    ]
    text = failed_run("1 failed", "E  assert 1 == 2\n", records)
    assert text.startswith("Failed: 1 failed\n\n--- grader ---\nE  assert 1 == 2\n\n--- the run ---\ntool: {")
    assert '"ok": false, "output": "error: no"}' in text and "x" * 301 not in text
    assert text.endswith('stop: {"status": "max_steps"}')


def test_the_improver_cannot_reach_what_is_held_out() -> None:
    """It imports nothing of harness-lab that reads tasks, graders or traces, and opens no file itself."""
    tree = ast.parse((SOURCE / "improver.py").read_text())
    assert not any(node.level for node in ast.walk(tree) if isinstance(node, ast.ImportFrom))
    imported = {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    imported |= {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    assert {name for name in imported if name.startswith("harness")} == {"harness.parts.tools", "harness.tools.shell"}
    assert not imported & {"pathlib", "os", "io", "importlib", "subprocess", "shutil"}
    calls = {node.func.id for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
    assert not calls & {"open", "__import__", "exec", "eval"}
