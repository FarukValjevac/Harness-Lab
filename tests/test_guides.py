from pathlib import Path

import pytest

from harness.guides import (
    FORMAT_HELP,
    SpecError,
    TaskSpec,
    available_docs,
    doc_tool,
    load_task,
    system_prompt,
    task_prompt,
)
from harness.model import ToolCall
from harness.tools import Toolbox
from harness.tools.files import Workspace


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    (tmp_path / "AGENTS.md").write_text("# Map\n- src/: code\n- tests/: pytest")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "architecture.md").write_text("Long architecture notes")
    return Workspace(tmp_path)


def test_prompt_contains_map_and_doc_names_but_not_doc_content(ws: Workspace) -> None:
    prompt = system_prompt(ws, "code")
    assert "- src/: code" in prompt
    assert "read_doc: architecture" in prompt
    assert "Long architecture notes" not in prompt


def test_guides_can_be_switched_off(ws: Workspace) -> None:
    prompt = system_prompt(ws, "code", guides=False)
    assert "AGENTS.md" not in prompt and "read_doc" not in prompt


def test_workspace_without_agents_md_works(tmp_path: Path) -> None:
    assert system_prompt(Workspace(tmp_path), "research").startswith("You are a careful researcher")


def test_read_doc(ws: Workspace) -> None:
    box = Toolbox([doc_tool(ws)])
    assert box.execute(ToolCall("c", "read_doc", {"name": "architecture"})).text == "Long architecture notes"
    assert "Available: architecture" in box.execute(ToolCall("c", "read_doc", {"name": "../AGENTS"})).text


def test_task_spec(tmp_path: Path) -> None:
    path = tmp_path / "t.toml"
    path.write_text('id = "add-slugify"\ngoal = "Add a slugify function"\nacceptance = ["tests pass"]\n')
    spec = load_task(path)
    assert task_prompt(spec) == "Task: Add a slugify function\n\nDone when:\n- tests pass"


def test_research_tasks_name_the_answer_format() -> None:
    spec = TaskSpec(id="ada", kind="research", goal="Who was Ada Lovelace?", acceptance=["cited answer"])
    assert task_prompt(spec) == f"Task: Who was Ada Lovelace?\n\nDone when:\n- cited answer\n\n{FORMAT_HELP}"


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ('id = "Bad Id"\ngoal = "Add a slugify function"\nacceptance = ["x"]', "id"),
        ('id = "ok"\ngoal = "Add a slugify function"\nacceptance = []', "acceptance"),
        ('id = "ok"\ngoal = "Add a slugify"\nacceptance = ["x"]\nextra = 1', "extra"),
        ("id = ", "cannot read"),
    ],
)
def test_invalid_specs_fail_clearly(tmp_path: Path, content: str, message: str) -> None:
    path = tmp_path / "t.toml"
    path.write_text(content)
    with pytest.raises(SpecError, match=message):
        load_task(path)


def test_research_guide_is_the_answer_format_not_the_code_map(ws: Workspace) -> None:
    prompt = system_prompt(ws, "research")
    assert "Sources:\n[1]" in prompt and "- src/: code" not in prompt
    assert "Sources:" not in system_prompt(ws, "research", guides=False)


def test_guides_are_read_only_from_inside_the_workspace(tmp_path: Path) -> None:
    root, outside = tmp_path / "ws", tmp_path / "outside"
    (root / "notes").mkdir(parents=True)
    outside.mkdir()
    for folder in (root / "notes", outside):
        (folder / "guide.md").write_text(f"from {folder.name}")
    ws = Workspace(root)
    box = Toolbox([doc_tool(ws)])

    def link(name: str, target: Path) -> None:
        (root / name).unlink(missing_ok=True)
        (root / name).symlink_to(target)

    link("AGENTS.md", root / "notes" / "guide.md")
    link("docs", root / "notes")
    assert "from notes" in system_prompt(ws, "code") and "read_doc: guide" in system_prompt(ws, "code")
    assert box.execute(ToolCall("c", "read_doc", {"name": "guide"})).text == "from notes"

    link("notes/loop.md", root / "notes" / "loop.md")
    link("notes/other.md", outside / "guide.md")
    assert available_docs(ws) == ["guide"]

    link("AGENTS.md", outside / "guide.md")
    link("docs", outside)
    assert system_prompt(ws, "code") == system_prompt(ws, "code", guides=False)
    assert "Available: none" in box.execute(ToolCall("c", "read_doc", {"name": "guide"})).text


@pytest.mark.parametrize("docs", ["the folder", "one document"])
def test_guides_in_a_closed_folder_count_as_absent(tmp_path: Path, no_entry: Path, docs: str) -> None:
    ws = Workspace(tmp_path)
    (tmp_path / "AGENTS.md").symlink_to(no_entry)
    if docs == "the folder":
        (tmp_path / "docs").symlink_to(no_entry.parent / "docs")
    else:
        (tmp_path / "docs").mkdir()
        (tmp_path / "docs" / "guide.md").symlink_to(no_entry)
    assert system_prompt(ws, "code") == system_prompt(ws, "code", guides=False)
