import asyncio
from pathlib import Path
from typing import Any

import pytest
from conftest import call_tool
from langchain.agents import create_agent
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.messages import HumanMessage, SystemMessage
from scripted import ScriptedModel, call, say

from harness.parts import Guides
from harness.parts.tools import MAX_OUTPUT_CHARS
from harness.tools.files import Workspace


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "AGENTS.md").write_text("# Map\n- src/: code\n- tests/: pytest")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text("Long architecture notes")
    return tmp_path


def run(guides: Guides, *script: Any, system: str | None = "You code.") -> ScriptedModel:
    model = ScriptedModel(script or [say("done")])
    create_agent(model, system_prompt=system, middleware=[guides]).invoke({"messages": [HumanMessage("go")]})
    return model


def test_prompt_contains_map_and_doc_names_but_not_doc_content(root: Path) -> None:
    assert run(Guides(root)).calls[0][0]["content"] == (
        "You code.\n\n# Workspace guide (AGENTS.md)\n# Map\n- src/: code\n- tests/: pytest\n\n"
        "More documentation is available with read_doc: architecture."
    )


def test_a_workspace_without_guides_leaves_the_prompt_alone(tmp_path: Path) -> None:
    assert run(Guides(tmp_path)).calls[0][0] == {"role": "system", "content": "You code."}


def test_a_guide_can_be_any_text_and_then_brings_no_tool() -> None:
    guides = Guides(text="End with sources.")
    assert run(guides).calls[0][0]["content"] == "You code.\n\nEnd with sources."
    assert run(guides, system=None).calls[0][0]["content"] == "End with sources."
    assert not guides.tools


def test_guides_reach_an_agent_that_runs_async() -> None:
    model = ScriptedModel([say("done")])
    agent = create_agent(model, system_prompt="You code.", middleware=[Guides(text="End with sources.")])
    asyncio.run(agent.ainvoke({"messages": [HumanMessage("go")]}))
    assert model.calls[0][0]["content"] == "You code.\n\nEnd with sources."


def test_a_system_prompt_in_blocks_keeps_them() -> None:
    cached: dict[str, Any] = {"type": "text", "text": "You code.", "cache_control": {"type": "ephemeral"}}
    sent: list[Any] = []

    def answer(request: ModelRequest[Any]) -> ModelResponse[Any]:
        sent.append(request.system_message)
        return ModelResponse([say("done")])

    request = ModelRequest(model=ScriptedModel([]), messages=[], system_message=SystemMessage([cached]))
    Guides(text="End with sources.").wrap_model_call(request, answer)
    assert sent[0].content == [cached, {"type": "text", "text": "End with sources."}]


def test_the_prompt_stays_the_same_when_the_map_changes(root: Path) -> None:
    guides = Guides(root)
    (root / "AGENTS.md").write_text("changed by the agent")
    assert "- src/: code" in run(guides).calls[0][0]["content"]


def test_read_doc(root: Path) -> None:
    script = call("read_doc", name="architecture"), call("read_doc", name="../AGENTS"), say("done")
    results = [m["content"] for m in run(Guides(root), *script).calls[-1] if m["role"] == "tool"]
    assert results == ["Long architecture notes", "error: no document '../AGENTS'. Available: architecture"]


def test_the_texts_of_the_documents_are_what_read_doc_answers(root: Path) -> None:
    docs = root / "docs"
    (docs / "long.md").write_text("long " * MAX_OUTPUT_CHARS)
    (docs / "latin.md").write_bytes(b"caf\xe9")
    (docs / "folder.md").mkdir()
    guides = Guides(root)
    answers = {call_tool(guides.tools, "read_doc", name=name) for name in ("architecture", "long")}
    assert guides.doc_texts() == answers  # the other two cannot be read


def test_documents_are_listed_by_name(root: Path) -> None:
    (root / "docs" / "architecture-old.md").write_text("old")
    assert list(Guides(root).docs()) == ["architecture", "architecture-old"]


@pytest.mark.parametrize("in_workspace", [True, False], ids=["the workspace's rule", "the part's own rule"])
def test_guides_are_read_only_from_inside_the_workspace(tmp_path: Path, in_workspace: bool) -> None:
    root, outside = tmp_path / "ws", tmp_path / "outside"
    (root / "notes").mkdir(parents=True)
    outside.mkdir()
    for folder in (root / "notes", outside):
        (folder / "guide.md").write_text(f"from {folder.name}")

    def guides() -> Guides:
        return Guides(root, may_read=Workspace(root).contains if in_workspace else None)

    def link(name: str, target: Path) -> None:
        (root / name).unlink(missing_ok=True)
        (root / name).symlink_to(target)

    link("AGENTS.md", root / "notes" / "guide.md")
    link("docs", root / "notes")
    kept = guides()
    assert "from notes" in kept.prompt and "read_doc: guide" in kept.prompt
    assert call_tool(kept.tools, "read_doc", name="guide") == "from notes"

    link("notes/other.md", outside / "guide.md")
    assert list(kept.docs()) == ["guide"]
    if in_workspace:
        link("notes/loop.md", root / "notes" / "loop.md")
        assert list(kept.docs()) == ["guide"]

    link("AGENTS.md", outside / "guide.md")
    link("docs", outside)
    assert guides().prompt == ""
    assert "Available: none" in call_tool(kept.tools, "read_doc", name="guide")


@pytest.mark.parametrize("docs", ["the folder", "one document"])
def test_guides_in_a_closed_folder_count_as_absent(tmp_path: Path, no_entry: Path, docs: str) -> None:
    (tmp_path / "AGENTS.md").symlink_to(no_entry)
    if docs == "the folder":
        (tmp_path / "docs").symlink_to(no_entry.parent / "docs")
    else:
        (tmp_path / "docs").mkdir()
        (tmp_path / "docs" / "guide.md").symlink_to(no_entry)
    ws = Workspace(tmp_path)
    assert Guides(ws.root, may_read=ws.contains).prompt == ""
