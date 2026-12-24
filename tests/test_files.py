import os
from pathlib import Path

import pytest

from harness.model import ToolCall
from harness.tools import Toolbox
from harness.tools.base import MAX_OUTPUT_CHARS
from harness.tools.files import Workspace, file_tools


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    root = tmp_path / "ws"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "app.py").write_text("def greet():\n    return 'hi'\n")
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("secret")
    (tmp_path / "outside.txt").write_text("private")
    return Workspace(root)


def run(ws: Workspace, name: str, **args: object) -> str:
    return Toolbox(file_tools(ws)).execute(ToolCall("c", name, dict(args))).text


def test_read_write_and_edit(ws: Workspace) -> None:
    assert "return 'hi'" in run(ws, "read_file", path="pkg/app.py")
    assert run(ws, "write_file", path="pkg/new/mod.py", content="x = 1\n") == "wrote 1 lines to pkg/new/mod.py"
    assert run(ws, "edit_file", path="pkg/app.py", old="'hi'", new="'hello'") == "edited pkg/app.py"
    assert "'hello'" in (ws.root / "pkg/app.py").read_text()
    assert ws.changed == {"pkg/new/mod.py", "pkg/app.py"}


@pytest.mark.parametrize("path", ["../outside.txt", "pkg/../../outside.txt", "/etc/passwd"])
def test_paths_outside_the_workspace_are_refused(ws: Workspace, path: str) -> None:
    for tool in ("read_file", "write_file"):
        text = run(ws, tool, path=path, content="x")
        assert text.startswith("error:"), text
    assert (ws.root.parent / "outside.txt").read_text() == "private"


def test_symlinks_leaving_the_workspace_are_refused(ws: Workspace) -> None:
    os.symlink(ws.root.parent / "outside.txt", ws.root / "link.txt")
    assert "outside the workspace" in run(ws, "read_file", path="link.txt")


@pytest.mark.parametrize(
    "path", [".git/config", ".GIT/config", ".Harness/features.json", ".harne\u017fs/features.json"]
)
def test_git_metadata_and_job_state_are_refused_in_any_letter_case(ws: Workspace, path: str) -> None:
    for tool in ("read_file", "write_file"):
        assert "managed by the harness" in run(ws, tool, path=path, content="x")


def test_edit_needs_exactly_one_match(ws: Workspace) -> None:
    missed = run(ws, "edit_file", path="pkg/app.py", old="nope", new="x")
    assert "not found" in missed and "return 'hi'" in missed  # shows the real content
    (ws.root / "dup.py").write_text("a\na\n")
    assert "occurs 2 times" in run(ws, "edit_file", path="dup.py", old="a", new="b")


def test_read_in_pages(ws: Workspace) -> None:
    (ws.root / "long.txt").write_text("\n".join(str(i) for i in range(1, 11)))
    text = run(ws, "read_file", path="long.txt", start_line=3, max_lines=2)
    assert text.splitlines() == ["long.txt (lines 3-4 of 10 — 6 more, use start_line=5)", "3", "4"]


def test_list_and_search_skip_tool_directories(ws: Workspace) -> None:
    assert run(ws, "list_files") == "pkg/app.py"
    assert run(ws, "search", pattern=r"return \w+|'hi'") == "pkg/app.py:2: return 'hi'"
    assert run(ws, "search", pattern="secret") == "no matches"
    assert run(ws, "search", pattern="(").startswith("error: invalid regular expression")


def test_large_output_is_truncated(ws: Workspace) -> None:
    (ws.root / "big.txt").write_text("x" * (MAX_OUTPUT_CHARS * 2))
    assert "[truncated" in run(ws, "read_file", path="big.txt")


def test_list_and_search_keep_only_links_that_stay_in_the_workspace(ws: Workspace) -> None:
    (ws.root / "outside.txt").symlink_to(ws.root.parent / "outside.txt")
    (ws.root / "config").symlink_to(".git/config")
    (ws.root / "app_link.py").symlink_to("pkg/app.py")
    assert run(ws, "list_files").splitlines() == ["app_link.py", "pkg/app.py"]
    assert run(ws, "search", pattern="private|secret") == "no matches"
    assert "app_link.py:2: return 'hi'" in run(ws, "search", pattern="return")


def test_a_link_to_itself_is_refused(ws: Workspace) -> None:
    (ws.root / "loop").symlink_to("loop")
    assert run(ws, "read_file", path="loop") == "error: 'loop' is a loop of links"


@pytest.mark.parametrize("path", ["loop/../out/new.txt", "via/new.txt"])
def test_a_path_that_continues_after_a_loop_of_links_is_refused(ws: Workspace, path: str) -> None:
    (ws.root / "loop").symlink_to("loop")
    (ws.root / "out").symlink_to(ws.root.parent)
    (ws.root / "via").symlink_to("loop/../out")
    assert run(ws, "write_file", path=path, content="x").startswith(f"error: '{path}' is ")
    assert not (ws.root.parent / "new.txt").exists()


def test_only_regular_files_are_written(ws: Workspace) -> None:
    os.mkfifo(ws.root / "pipe")
    reader = os.open(ws.root / "pipe", os.O_RDONLY | os.O_NONBLOCK)  # with a reader, opening it to write cannot wait
    try:
        for tool in ("write_file", "read_file", "search"):
            text = run(ws, tool, path="pipe", content="x", pattern="x")
            assert text == "error: 'pipe' is not a regular file or folder"
    finally:
        os.close(reader)
    assert run(ws, "list_files") == "pkg/app.py"


def test_links_into_a_closed_folder_are_left_out(ws: Workspace, no_entry: Path) -> None:
    (ws.root / "closed.py").symlink_to(no_entry)
    (ws.root / "closed").symlink_to(no_entry.parent)
    assert run(ws, "list_files") == "pkg/app.py"
    assert run(ws, "search", pattern="return") == "pkg/app.py:2: return 'hi'"


def test_links_that_cannot_be_followed_are_left_out(ws: Workspace) -> None:
    (ws.root / "long.py").symlink_to("x" * 300)
    (ws.root / "long").symlink_to("x" * 300 + "/file.py")
    assert run(ws, "read_file", path="long.py").startswith("error: 'long.py' cannot be used")
    assert run(ws, "list_files") == "pkg/app.py"
    assert run(ws, "search", pattern="return") == "pkg/app.py:2: return 'hi'"


@pytest.mark.skipif(os.geteuid() == 0, reason="root may enter every folder")
def test_a_link_into_a_closed_folder_of_the_workspace_is_left_out(ws: Workspace) -> None:
    (ws.root / "closed").mkdir()
    (ws.root / "link.py").symlink_to("closed/file.py")
    (ws.root / "closed").chmod(0)
    try:
        assert run(ws, "list_files") == "pkg/app.py"
    finally:
        (ws.root / "closed").chmod(0o700)
