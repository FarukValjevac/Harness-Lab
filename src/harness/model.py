"""The model side of the harness: one small interface, a real client and a scripted fake.

Messages use the OpenAI chat format (dicts with role/content/tool_calls), so any
OpenAI-compatible server works: Ollama, LM Studio, GitHub Models, vLLM ...
"""

import json
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from harness.config import ModelConfig

Message = dict[str, Any]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]

    def to_openai(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": self.parameters},
        }


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    error: str | None = None
    """Set when the model produced arguments that are not a JSON object."""


@dataclass(frozen=True)
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0


@dataclass(frozen=True)
class Reply:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: Usage = Usage()

    def as_message(self) -> Message:
        """The assistant message to append to the conversation."""
        msg: Message = {"role": "assistant", "content": self.content}
        if self.tool_calls:
            msg["tool_calls"] = [
                {
                    "id": c.id,
                    "type": "function",
                    "function": {"name": c.name, "arguments": json.dumps(c.arguments)},
                }
                for c in self.tool_calls
            ]
        return msg


class ModelError(RuntimeError):
    """The model endpoint failed (network, HTTP error, unusable response)."""


class Model(Protocol):
    name: str

    def chat(self, messages: Sequence[Message], tools: Sequence[ToolSpec] = ()) -> Reply: ...


# ── Parsing ────────────────────────────────────────────────────────────────────


def _parse_arguments(raw: object) -> tuple[dict[str, Any], str | None]:
    if isinstance(raw, dict):
        return raw, None
    if not isinstance(raw, str) or not raw.strip():
        return {}, None
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        return {}, f"arguments are not valid JSON ({exc.msg})"
    return (value, None) if isinstance(value, dict) else ({}, "arguments must be a JSON object")


_JSON_BLOCK = re.compile(r"^\s*(?:```(?:json)?\s*)?(\{.*\})\s*(?:```)?\s*$", re.DOTALL)


_NAMED_TOOL = re.compile(r'"name"\s*:\s*"([\w-]+)"')


def _lenient_json(text: str) -> object:
    """Small models write JSON with raw newlines inside strings and \\' escapes; accept both."""
    return json.loads(text.replace("\\'", "'"), strict=False)


def _tool_call_in_content(content: str, tool_names: set[str]) -> ToolCall | None:
    """Small local models sometimes write the tool call as JSON text instead of using the API."""
    match = _JSON_BLOCK.match(content)
    if not match:
        return None
    try:
        data = _lenient_json(match.group(1))
    except json.JSONDecodeError as exc:
        named = _NAMED_TOOL.search(match.group(1))
        if named and named.group(1) in tool_names:  # clearly meant as a tool call: say why it failed
            return ToolCall("call_text_0", named.group(1), {}, error=f"your tool call is not valid JSON ({exc.msg})")
        return None
    if not isinstance(data, dict) or data.get("name") not in tool_names:
        return None
    args, error = _parse_arguments(data.get("arguments", data.get("parameters", {})))
    return ToolCall(id="call_text_0", name=str(data["name"]), arguments=args, error=error)


def parse_reply(data: dict[str, Any], tool_names: set[str]) -> Reply:
    try:
        message = data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ModelError(f"unexpected response: {str(data)[:200]}") from exc
    content = message.get("content") or ""
    calls = []
    for i, raw in enumerate(message.get("tool_calls") or []):
        fn = raw.get("function", {})
        args, error = _parse_arguments(fn.get("arguments"))
        calls.append(ToolCall(id=raw.get("id") or f"call_{i}", name=fn.get("name", ""), arguments=args, error=error))
    if not calls and tool_names and (embedded := _tool_call_in_content(content, tool_names)):
        calls, content = [embedded], ""
    usage = data.get("usage") or {}
    return Reply(
        content=content,
        tool_calls=calls,
        usage=Usage(usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)),
    )


# ── Real client ────────────────────────────────────────────────────────────────


class OpenAICompatibleModel:
    """Talks to any server that implements `POST /chat/completions`."""

    def __init__(
        self,
        config: ModelConfig,
        transport: httpx.BaseTransport | None = None,
        retries: int = 2,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.name = config.model
        self.config = config
        key = config.api_key()
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        self._http = httpx.Client(base_url=config.url(), headers=headers, timeout=config.timeout_s, transport=transport)
        self._retries = retries
        self._sleep = sleep

    def chat(self, messages: Sequence[Message], tools: Sequence[ToolSpec] = ()) -> Reply:
        body: dict[str, Any] = {
            "model": self.config.model,
            "messages": list(messages),
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
        }
        if tools:
            body["tools"] = [t.to_openai() for t in tools]
        for attempt in range(self._retries + 1):
            try:
                response = self._http.post("/chat/completions", json=body)
            except httpx.TransportError as exc:
                error: str = f"cannot reach {self.config.url()}: {exc}"
            else:
                if response.status_code < 400:
                    return parse_reply(response.json(), {t.name for t in tools})
                error = f"HTTP {response.status_code}: {response.text[:300]}"
                if response.status_code < 500 and response.status_code != 429:
                    raise ModelError(error)
            if attempt < self._retries:
                self._sleep(2**attempt)
        raise ModelError(error)


# ── Fake for tests ─────────────────────────────────────────────────────────────


class FakeModel:
    """Replays scripted replies and records what it was sent. Deterministic and offline."""

    def __init__(self, script: Sequence[Reply | Callable[[Sequence[Message]], Reply]], name: str = "fake") -> None:
        self.name = name
        self._script = list(script)
        self.calls: list[list[Message]] = []

    def chat(self, messages: Sequence[Message], tools: Sequence[ToolSpec] = ()) -> Reply:
        self.calls.append([dict(m) for m in messages])
        if not self._script:
            raise ModelError("FakeModel script is exhausted")
        step = self._script.pop(0)
        return step if isinstance(step, Reply) else step(messages)


def say(text: str) -> Reply:
    """A final answer (no tool calls)."""
    return Reply(content=text)


def call(name: str, **arguments: Any) -> Reply:
    """A reply with a single tool call."""
    return Reply(tool_calls=[ToolCall(id=f"call_{name}", name=name, arguments=arguments)])


def create_model(config: ModelConfig) -> Model:
    return OpenAICompatibleModel(config)
