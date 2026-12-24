"""Guides steer the agent *before* it acts: its role, the workspace map (AGENTS.md) and the task spec.

Long documentation stays out of the prompt; the agent pulls it in with `read_doc` when it needs it.
Small models have small context windows, so a short map beats a long manual.
"""

import tomllib
from pathlib import Path
from typing import Literal

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from harness.tools.base import ToolError, make_tool
from harness.tools.files import Workspace

Kind = Literal["code", "research"]

ROLES: dict[Kind, str] = {
    "code": (
        "You are a careful software engineer working in a Python repository through tools.\n"
        "Rules:\n"
        "- Look before you change: list and read the relevant files first. Never guess file contents.\n"
        "- Change one thing at a time with edit_file, then run the tests with run_command.\n"
        "- Only change what the task needs.\n"
        "- When the task is complete, reply with a short summary of what you changed, without a tool call."
    ),
    "research": (
        "You are a careful researcher. You answer questions using sources you have actually read through tools.\n"
        "Rules:\n"
        "- Search, then read the pages you want to use. Never cite a page you have not fetched.\n"
        "- Every paragraph needs at least one citation like [1]; quotes must be copied exactly from the page.\n"
        "- When you are done, reply with the final answer only, without a tool call."
    ),
}

FORMAT_HELP = "End the answer with a 'Sources:' section listing each source as '[n] URL'."


class TaskSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    kind: Kind = "code"
    goal: str = Field(min_length=10)
    acceptance: list[str] = Field(min_length=1)
    hints: list[str] = []


class SpecError(ValueError):
    pass


def load_task(path: Path) -> TaskSpec:
    try:
        return TaskSpec.model_validate(tomllib.loads(path.read_text()))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise SpecError(f"cannot read task {path}: {exc}") from exc
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        raise SpecError(f"invalid task {path.name}: {problems}") from exc


def task_prompt(spec: TaskSpec) -> str:
    lines = [f"Task: {spec.goal}", "", "Done when:", *(f"- {a}" for a in spec.acceptance)]
    if spec.hints:
        lines += ["", "Hints:", *(f"- {h}" for h in spec.hints)]
    if spec.kind == "research":  # in every configuration: the grader needs it, so it is part of the task, not a guide
        lines += ["", FORMAT_HELP]
    return "\n".join(lines)


def docs_dir(ws: Workspace) -> Path:
    return ws.root / "docs"


def available_docs(ws: Workspace) -> list[str]:
    folder = docs_dir(ws)
    if not (ws.contains(folder) and folder.is_dir()):
        return []
    return sorted(p.stem for p in folder.glob("*.md") if ws.contains(p))


RESEARCH_FORMAT = (
    "# Answer format\n"
    "Write short paragraphs. End every paragraph with citations like [1] or [1][2].\n"
    "Finish with a sources section, one fetched URL per line:\n\n"
    "Sources:\n[1] https://en.wikipedia.org/wiki/Example\n[2] https://example.org/page"
)


def system_prompt(ws: Workspace, kind: Kind, guides: bool = True) -> str:
    parts = [ROLES[kind]]
    if kind == "research":  # the workspace map is about code; the research guide is the answer format
        return "\n\n".join([*parts, RESEARCH_FORMAT] if guides else parts)
    agents_md = ws.root / "AGENTS.md"
    if guides and ws.contains(agents_md) and agents_md.is_file():
        parts.append(f"# Workspace guide (AGENTS.md)\n{agents_md.read_text().strip()}")
    if guides and (docs := available_docs(ws)):
        parts.append(f"More documentation is available with read_doc: {', '.join(docs)}.")
    return "\n\n".join(parts)


class DocArgs(BaseModel):
    name: str = Field(description="Document name, as listed in the system prompt")


def doc_tool(ws: Workspace) -> StructuredTool:
    def read_doc(name: str) -> str:
        docs = available_docs(ws)
        if name.removesuffix(".md") not in docs:
            raise ToolError(f"no document '{name}'. Available: {', '.join(docs) or 'none'}")
        return (docs_dir(ws) / f"{name.removesuffix('.md')}.md").read_text()

    return make_tool("read_doc", "Read a project document from docs/ by name.", DocArgs, read_doc)
