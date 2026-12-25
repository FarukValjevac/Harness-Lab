"""Hands tool errors back to the model."""

from collections.abc import Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState
from langchain_core.messages import ToolMessage
from langgraph.errors import GraphBubbleUp


class ToolErrors(AgentMiddleware[AgentState[Any], Any, Any]):
    """Returns a tool's error to the model as the tool's result instead of crashing the run."""

    def wrap_tool_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        try:
            return handler(request)
        except GraphBubbleUp:
            raise
        except Exception as exc:
            return self._error_message(request, exc)

    async def awrap_tool_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        try:
            return await handler(request)
        except GraphBubbleUp:
            raise
        except Exception as exc:
            return self._error_message(request, exc)

    def _error_message(self, request: Any, exc: Exception) -> ToolMessage:
        return ToolMessage(
            content=f"{request.tool_call['name']} failed with {type(exc).__name__}: {exc}",
            tool_call_id=request.tool_call["id"],
            name=request.tool_call["name"],
            status="error",
        )
