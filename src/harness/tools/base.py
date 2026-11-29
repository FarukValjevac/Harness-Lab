"""Tool plumbing: argument validation, error handling and output limits in one place."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from harness.model import ToolCall, ToolSpec

MAX_OUTPUT_CHARS = 8_000


class ToolError(Exception):
    """An expected failure the agent should read and react to (bad path, command refused ...)."""


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args: type[BaseModel]
    run: Callable[[Any], str]

    @property
    def spec(self) -> ToolSpec:
        schema = self.args.model_json_schema()
        schema.pop("title", None)
        return ToolSpec(self.name, self.description, schema)


@dataclass(frozen=True)
class ToolResult:
    text: str
    ok: bool


def truncate(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return f"{text[:limit]}\n… [truncated {len(text) - limit} characters]"


class Toolbox:
    def __init__(self, tools: Iterable[Tool] = ()) -> None:
        self._tools: dict[str, Tool] = {}
        for tool in tools:
            self.add(tool)

    def add(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def __contains__(self, name: str) -> bool:
        return name in self._tools

    @property
    def names(self) -> list[str]:
        return list(self._tools)

    @property
    def specs(self) -> list[ToolSpec]:
        return [t.spec for t in self._tools.values()]

    def execute(self, call: ToolCall) -> ToolResult:
        """Run a tool call. Never raises: every problem becomes text the model can act on."""
        tool = self._tools.get(call.name)
        if tool is None:
            return ToolResult(f"error: unknown tool '{call.name}'. Available: {', '.join(self.names)}", False)
        if call.error:
            return ToolResult(f"error: {call.error}", False)
        try:
            args = tool.args.model_validate(call.arguments)
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(map(str, e['loc'])) or 'arguments'}: {e['msg']}" for e in exc.errors()
            )
            return ToolResult(f"error: invalid arguments for {call.name}: {problems}", False)
        try:
            return ToolResult(truncate(tool.run(args)), True)
        except ToolError as exc:
            return ToolResult(f"error: {exc}", False)
        except Exception as exc:  # a bug in a tool must not kill the run
            return ToolResult(f"error: {call.name} failed unexpectedly: {type(exc).__name__}: {exc}", False)
