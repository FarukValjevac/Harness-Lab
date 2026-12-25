"""Repairs tool calls as small models write them: as JSON text, with lenient JSON, or with broken arguments."""

import json
import re
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import uuid4

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain.agents.middleware.types import ToolCallRequest
from langchain_core.messages import AIMessage, ToolCall, ToolMessage
from langchain_core.messages.tool import tool_call
from langchain_core.tools import BaseTool

ARGUMENT_ERRORS = "argument_errors"
"""Where a repaired message keeps what is wrong with a call's arguments, by tool call id."""


def _parse_arguments(raw: object) -> tuple[dict[str, Any], str | None]:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return {}, None
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
    except json.JSONDecodeError as exc:
        return {}, f"arguments are not valid JSON ({exc.msg})"
    return (value, None) if isinstance(value, dict) else ({}, "arguments must be a JSON object")


_JSON_BLOCK = re.compile(r"^\s*(?:```(?:json)?\s*)?(\{.*\})\s*(?:```)?\s*$", re.DOTALL)


_NAMED_TOOL = re.compile(r'"name"\s*:\s*"([\w-]+)"')


def _lenient_json(text: str) -> object:
    """Small models write JSON with raw newlines inside strings and \\' escapes; accept both."""
    return json.loads(text.replace("\\'", "'"), strict=False)


def _tool_call_in_content(content: str, tool_names: set[str]) -> tuple[str, dict[str, Any], str | None] | None:
    """The (name, arguments, error) of a tool call that is written as JSON text instead of using the API."""
    match = _JSON_BLOCK.match(content)
    if not match:
        return None
    try:
        data = _lenient_json(match.group(1))
    except json.JSONDecodeError as exc:
        named = _NAMED_TOOL.search(match.group(1))
        if named and named.group(1) in tool_names:  # clearly meant as a tool call: say why it failed
            return named.group(1), {}, f"your tool call is not valid JSON ({exc.msg})"
        return None
    if not isinstance(data, dict) or data.get("name") not in tool_names:
        return None
    return str(data["name"]), *_parse_arguments(data.get("arguments", data.get("parameters", {})))


def call_with_id(name: str, args: dict[str, Any], given: str | None) -> ToolCall:
    """The call with the id the model gave it, or a new one: its result has to name the call it answers."""
    return tool_call(name=name, args=args, id=given or f"call_{uuid4().hex}")


def repaired(message: AIMessage, tool_names: set[str]) -> AIMessage:
    """The message with every tool call it was meant to make, each with an id; see also `argument_error`."""
    calls = [call_with_id(c["name"], c["args"], c["id"]) for c in message.tool_calls]
    errors: dict[str | None, str | None] = {}
    content = message.content
    for invalid in message.invalid_tool_calls:
        args, error = _parse_arguments(invalid["args"])
        calls.append(call_with_id(invalid["name"] or "", args, invalid["id"]))
        errors[calls[-1]["id"]] = error
    if not calls and (embedded := _tool_call_in_content(message.text, tool_names)):
        name, args, error = embedded
        calls, content = [call_with_id(name, args, None)], ""
        errors[calls[-1]["id"]] = error
    return message.model_copy(
        update={
            "content": content,
            "tool_calls": calls,
            "invalid_tool_calls": [],
            "additional_kwargs": {**message.additional_kwargs, ARGUMENT_ERRORS: errors},
        }
    )


def argument_error(message: AIMessage, call: ToolCall) -> str | None:
    """What is wrong with the arguments of a call in a repaired message, if they could not be read."""
    error: str | None = message.additional_kwargs.get(ARGUMENT_ERRORS, {}).get(call["id"])
    return error


class ToolRepair(AgentMiddleware[Any, Any, Any]):
    """Repairs the model's tool calls and answers those that cannot be run with an error the model can act on."""

    def wrap_model_call(
        self, request: ModelRequest[Any], handler: Callable[[ModelRequest[Any]], ModelResponse[Any]]
    ) -> ModelResponse[Any]:
        return self._repaired(request, handler(request))

    async def awrap_model_call(
        self, request: ModelRequest[Any], handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]]
    ) -> ModelResponse[Any]:
        return self._repaired(request, await handler(request))

    def wrap_tool_call(self, request: ToolCallRequest, handler: Callable[[ToolCallRequest], Any]) -> Any:
        return self._refusal(request) or handler(request)

    async def awrap_tool_call(
        self, request: ToolCallRequest, handler: Callable[[ToolCallRequest], Awaitable[Any]]
    ) -> Any:
        return self._refusal(request) or await handler(request)

    def _repaired(self, request: ModelRequest[Any], response: ModelResponse[Any]) -> ModelResponse[Any]:
        names = {tool.name for tool in request.tools if isinstance(tool, BaseTool)}
        response.result = [repaired(m, names) if isinstance(m, AIMessage) else m for m in response.result]
        return response

    def _refusal(self, request: ToolCallRequest) -> ToolMessage | None:
        """The answer to a call that cannot be run."""
        call = request.tool_call
        if request.tool is None:
            available = ", ".join(tool.name for tool in request.runtime.tools)
            error: str | None = f"unknown tool '{call['name']}'. Available: {available}"
        else:
            error = argument_error(request.state["messages"][-1], call)
        if error is None:
            return None
        return ToolMessage(f"error: {error}", tool_call_id=call["id"], name=call["name"], status="error")
