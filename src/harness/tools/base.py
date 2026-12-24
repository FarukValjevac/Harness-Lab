"""Tool plumbing: argument validation, error texts and output limits in one place."""

from collections.abc import Callable
from typing import Any

from langchain_core.tools import StructuredTool, ToolException
from pydantic import BaseModel, ValidationError

MAX_OUTPUT_CHARS = 8_000


class ToolError(ToolException):
    """An expected failure the agent should read and react to (bad path, command refused ...)."""


def truncate(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return f"{text[:limit]}\n… [truncated {len(text) - limit} characters]"


def make_tool(name: str, description: str, args: type[BaseModel], run: Callable[..., str]) -> StructuredTool:
    """A LangChain tool that validates its arguments with `args` and answers a problem with text to act on."""

    def limited(**arguments: Any) -> str:
        return truncate(run(**arguments))

    def invalid(exc: Any) -> str:
        assert isinstance(exc, ValidationError)
        problems = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'arguments'}: {e['msg']}" for e in exc.errors())
        return f"error: invalid arguments for {name}: {problems}"

    return StructuredTool(
        name=name,
        description=description,
        args_schema=args,
        func=limited,
        handle_tool_error=lambda exc: f"error: {exc}",
        handle_validation_error=invalid,
    )
