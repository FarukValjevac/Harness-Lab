"""Tool plumbing: argument validation, error texts and output limits in one place."""

from collections.abc import Callable
from typing import Any

from langchain_core.tools import StructuredTool, ToolException
from pydantic import BaseModel, ValidationError

MAX_OUTPUT_CHARS = 8_000


class ToolError(ToolException):
    """An expected failure the agent should read and react to (bad path, command refused ...)."""


class SandboxError(Exception):
    """No command can run, whatever the agent does. Ends the run: the agent could only waste its steps on it."""


def problems(exc: ValidationError, whole: str = "") -> list[str]:
    """What is wrong, one line per problem with where it is; `whole` names the input if it is wrong as a whole."""
    found = []
    for error in exc.errors():
        where, message = ".".join(map(str, error["loc"])) or whole, error["msg"].removeprefix("Value error, ")
        found.append(f"{where}: {message}" if where else message)
    return found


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
        return f"error: invalid arguments for {name}: {'; '.join(problems(exc, 'arguments'))}"

    return StructuredTool(
        name=name,
        description=description,
        args_schema=args,
        func=limited,
        handle_tool_error=lambda exc: f"error: {exc}",
        handle_validation_error=invalid,
    )
