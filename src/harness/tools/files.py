"""File and search tools. Every path is resolved inside the workspace; nothing outside is reachable."""

import os
import re
import stat
from pathlib import Path

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from harness.parts.tools import ToolError, make_tool

SKIP_DIRS = {
    ".git",
    ".harness",
    ".venv",
    "node_modules",
    "__pycache__",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
    ".hypothesis",
}
PROTECTED = {".git", ".harness"}
"""Job state and version control belong to the harness, not the agent or its commands."""
MAX_LIST = 200
MAX_MATCHES = 100
SHOW_ON_MISS = 60
"""When an edit misses, show the file: small models often guess contents instead of reading them."""


class Workspace:
    """The one directory the agent may work in. Remembers which files it changed."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.changed: set[str] = set()

    def resolve(self, path: str) -> Path:
        if Path(path).is_absolute():
            raise ToolError(f"use a path relative to the workspace, not '{path}'")
        # follows symlinks, so links pointing outside are caught too
        target = Path(os.path.realpath(self.root / path))
        if target != self.root and not target.is_relative_to(self.root):
            raise ToolError(f"'{path}' is outside the workspace")
        if target != self.root and target.relative_to(self.root).parts[0].casefold() in PROTECTED:
            raise ToolError(f"'{path}' is managed by the harness and cannot be accessed")
        # only a completely resolved path counts; with a loop of links there is none
        if os.path.islink(target) or os.path.realpath(target) != str(target):
            raise ToolError(f"'{path}' is a loop of links")
        try:
            mode = target.stat().st_mode
        except FileNotFoundError:
            return target
        except OSError as exc:
            raise ToolError(f"'{path}' cannot be used: {exc.strerror}") from None
        if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
            raise ToolError(f"'{path}' is not a regular file or folder")
        return target

    def relative(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def contains(self, path: Path) -> bool:
        """Whether a path in the workspace still leads to a place the agent may use once links are followed.

        Ask this first: `is_file` and `is_dir` raise when a link leads into a folder the user may not enter.
        """
        try:
            self.resolve(self.relative(path))
        except ToolError:
            return False
        return True

    def files(self, under: Path) -> list[Path]:
        if under.is_file():
            return [under]
        return sorted(
            p
            for p in under.rglob("*")
            if not SKIP_DIRS.intersection(p.relative_to(self.root).parts) and self.contains(p) and p.is_file()
        )


class ReadArgs(BaseModel):
    path: str = Field(description="File path relative to the workspace")
    start_line: int = Field(1, ge=1, description="First line to read")
    max_lines: int = Field(400, ge=1, le=2000, description="How many lines to read")


class WriteArgs(BaseModel):
    path: str = Field(description="File path relative to the workspace")
    content: str = Field(description="The complete new file content")


class EditArgs(BaseModel):
    path: str = Field(description="File path relative to the workspace")
    old: str = Field(description="Exact text to replace; must occur exactly once")
    new: str = Field(description="Replacement text")


class ListArgs(BaseModel):
    path: str = Field(".", description="Directory relative to the workspace")


class SearchArgs(BaseModel):
    pattern: str = Field(description="Regular expression to search for")
    path: str = Field(".", description="File or directory to search in")


def file_tools(ws: Workspace) -> list[StructuredTool]:
    def existing_file(path: str) -> Path:
        target = ws.resolve(path)
        if not target.is_file():
            raise ToolError(f"no such file: {path}")
        return target

    def read_file(path: str, start_line: int, max_lines: int) -> str:
        lines = existing_file(path).read_text(errors="replace").splitlines()
        end = min(len(lines), start_line - 1 + max_lines)
        body = "\n".join(lines[start_line - 1 : end])
        more = f" — {len(lines) - end} more, use start_line={end + 1}" if end < len(lines) else ""
        return f"{path} (lines {start_line}-{end} of {len(lines)}{more})\n{body}"

    def write_file(path: str, content: str) -> str:
        target = ws.resolve(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        ws.changed.add(ws.relative(target))
        return f"wrote {len(content.splitlines())} lines to {path}"

    def edit_file(path: str, old: str, new: str) -> str:
        target = existing_file(path)
        text = target.read_text()
        count = text.count(old) if old else 0
        if count == 0:
            lines = text.splitlines()
            shown = "\n".join(lines[:SHOW_ON_MISS])
            more = f"\n… {len(lines) - SHOW_ON_MISS} more lines" if len(lines) > SHOW_ON_MISS else ""
            raise ToolError(
                f"the text to replace was not found in {path}. Copy it exactly from the current content:\n{shown}{more}"
            )
        if count > 1:
            raise ToolError(f"the text to replace occurs {count} times in {path}; include more context")
        target.write_text(text.replace(old, new, 1))
        ws.changed.add(ws.relative(target))
        return f"edited {path}"

    def list_files(path: str) -> str:
        files = [ws.relative(p) for p in ws.files(ws.resolve(path))]
        if not files:
            return "no files"
        extra = f"\n… and {len(files) - MAX_LIST} more" if len(files) > MAX_LIST else ""
        return "\n".join(files[:MAX_LIST]) + extra

    def search(pattern: str, path: str) -> str:
        try:
            regex = re.compile(pattern)
        except re.error as exc:
            raise ToolError(f"invalid regular expression: {exc}") from None
        matches = []
        for file in ws.files(ws.resolve(path)):
            try:
                lines = file.read_text().splitlines()
            except UnicodeDecodeError:
                continue
            matches += [
                f"{ws.relative(file)}:{n}: {line.strip()}" for n, line in enumerate(lines, 1) if regex.search(line)
            ]
        if not matches:
            return "no matches"
        extra = f"\n… and {len(matches) - MAX_MATCHES} more" if len(matches) > MAX_MATCHES else ""
        return "\n".join(matches[:MAX_MATCHES]) + extra

    return [
        make_tool("read_file", "Read a text file from the workspace.", ReadArgs, read_file),
        make_tool("write_file", "Create or overwrite a file with the given content.", WriteArgs, write_file),
        make_tool("edit_file", "Replace one exact, unique piece of text in a file.", EditArgs, edit_file),
        make_tool("list_files", "List files in a workspace directory.", ListArgs, list_files),
        make_tool("search", "Search files for a regular expression; returns file:line: text.", SearchArgs, search),
    ]
