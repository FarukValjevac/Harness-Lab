"""Hands tool errors back to the model."""

from typing import Any

from langchain.agents.middleware import ToolErrorMiddleware
from langchain.agents.middleware.types import ToolCallRequest

from harness.parts.tools import ToolError


def failure(exc: Exception, request: ToolCallRequest) -> str:
    if isinstance(exc, ToolError):  # expected, but raised by another part: the tool itself answers its own
        return f"error: {exc}"
    return f"error: {request.tool_call['name']} failed unexpectedly: {type(exc).__name__}: {exc}"


class ToolErrors(ToolErrorMiddleware[Any, Any]):
    """Returns every error of a tool to the model as the tool's result instead of crashing the run."""

    def __init__(self) -> None:
        super().__init__(failure)
