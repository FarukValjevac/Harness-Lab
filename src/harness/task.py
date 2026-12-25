"""What the agent is asked to do: the role for each kind of task, the task spec and its prompt."""

import tomllib
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from harness.parts.citations import FORMAT_HELP
from harness.parts.reviewer import Kind
from harness.parts.tools import problems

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


class TaskSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    kind: Kind = "code"
    goal: str = Field(min_length=10)
    acceptance: list[str] = Field(min_length=1)
    hints: list[str] = []
    features: list["TaskSpec"] = Field(default=[], exclude_if=lambda features: not features)
    """The parts of a long job, in the order they are built. The job's own goal and criteria are for whoever reads it:
    a worker sees one feature."""

    @model_validator(mode="after")
    def _is_one_job(self) -> Self:
        ids = [feature.id for feature in self.features]
        if twice := next((name for name in ids if ids.count(name) > 1), None):
            raise ValueError(f'two features are named "{twice}"')
        everything: list[TaskSpec] = [self, *self.features]
        if self.features and any(step.kind != "code" for step in everything):
            raise ValueError("a job and its features are code tasks")
        if any(feature.features for feature in self.features):
            raise ValueError("a feature has no features of its own")
        return self

    @property
    def steps(self) -> list["TaskSpec"]:
        """What the harness works on one by one: the features of a job, or the task itself."""
        return self.features or [self]


class SpecError(ValueError):
    pass


def load_task(path: Path) -> TaskSpec:
    try:
        return TaskSpec.model_validate(tomllib.loads(path.read_text()))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise SpecError(f"cannot read task {path}: {exc}") from exc
    except ValidationError as exc:
        raise SpecError(f"invalid task {path.name}: {'; '.join(problems(exc))}") from exc


def task_prompt(spec: TaskSpec) -> str:
    lines = [f"Task: {spec.goal}", "", "Done when:", *(f"- {a}" for a in spec.acceptance)]
    if spec.hints:
        lines += ["", "Hints:", *(f"- {h}" for h in spec.hints)]
    if spec.kind == "research":  # in every configuration: the grader needs it, so it is part of the task, not a guide
        lines += ["", FORMAT_HELP]
    return "\n".join(lines)


RESEARCH_FORMAT = (
    "# Answer format\n"
    "Write short paragraphs. End every paragraph with citations like [1] or [1][2].\n"
    "Finish with a sources section, one fetched URL per line:\n\n"
    "Sources:\n[1] https://en.wikipedia.org/wiki/Example\n[2] https://example.org/page"
)
