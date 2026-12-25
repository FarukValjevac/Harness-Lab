"""Tools the agent can call. Each tool validates its own arguments with a pydantic model."""

from harness.parts.tools import ToolError, make_tool

__all__ = ["ToolError", "make_tool"]
