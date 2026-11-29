import json
from typing import Any

import httpx
import pytest

from harness.config import ModelConfig
from harness.model import FakeModel, ModelError, OpenAICompatibleModel, ToolSpec, call, parse_reply, say

READ = ToolSpec("read_file", "Read a file", {"type": "object", "properties": {"path": {"type": "string"}}})


def completion(message: dict[str, Any]) -> dict[str, Any]:
    return {"choices": [{"message": message}], "usage": {"prompt_tokens": 7, "completion_tokens": 3}}


def tool_call(name: str, arguments: str) -> dict[str, Any]:
    return {"id": "c1", "type": "function", "function": {"name": name, "arguments": arguments}}


def test_parses_tool_calls_and_usage() -> None:
    reply = parse_reply(
        completion({"content": None, "tool_calls": [tool_call("read_file", '{"path": "a.py"}')]}),
        {"read_file"},
    )
    assert reply.tool_calls[0].name == "read_file"
    assert reply.tool_calls[0].arguments == {"path": "a.py"}
    assert reply.usage.prompt_tokens == 7


def test_malformed_arguments_become_an_error_not_a_crash() -> None:
    reply = parse_reply(completion({"tool_calls": [tool_call("read_file", "{path: a.py")]}), {"read_file"})
    assert reply.tool_calls[0].error is not None
    assert reply.tool_calls[0].arguments == {}


def test_tool_call_written_as_json_text_is_recovered() -> None:
    content = '```json\n{"name": "read_file", "arguments": {"path": "a.py"}}\n```'
    reply = parse_reply(completion({"content": content}), {"read_file"})
    assert reply.tool_calls[0].arguments == {"path": "a.py"}
    assert reply.content == ""


def test_plain_json_answer_is_not_mistaken_for_a_tool_call() -> None:
    reply = parse_reply(completion({"content": '{"name": "Ada"}'}), {"read_file"})
    assert reply.tool_calls == []


def test_unexpected_response_raises_model_error() -> None:
    with pytest.raises(ModelError):
        parse_reply({"error": "boom"}, set())


def client(handler: Any, **config: Any) -> OpenAICompatibleModel:
    return OpenAICompatibleModel(ModelConfig(**config), transport=httpx.MockTransport(handler), sleep=lambda _: None)


def test_sends_tools_and_auth_header(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "secret")
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization")
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=completion({"content": "hi"}))

    reply = client(handler, provider="github", model="openai/gpt-4.1-mini").chat(
        [{"role": "user", "content": "x"}], [READ]
    )
    assert reply.content == "hi"
    assert seen["auth"] == "Bearer secret"
    assert seen["url"] == "https://models.github.ai/inference/chat/completions"
    assert seen["body"]["tools"][0]["function"]["name"] == "read_file"
    assert seen["body"]["max_tokens"] == 1500


def test_retries_server_errors_then_succeeds() -> None:
    responses = iter([httpx.Response(503, text="busy"), httpx.Response(200, json=completion({"content": "ok"}))])
    assert client(lambda _: next(responses)).chat([]).content == "ok"


def test_client_errors_are_not_retried() -> None:
    attempts = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        return httpx.Response(404, text="model not found")

    with pytest.raises(ModelError, match="404"):
        client(handler).chat([])
    assert len(attempts) == 1


def test_unreachable_server_raises_model_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(ModelError, match="cannot reach"):
        client(handler).chat([])


def test_fake_model_replays_and_records() -> None:
    fake = FakeModel([call("read_file", path="a.py"), say("done")])
    assert fake.chat([{"role": "user", "content": "go"}]).tool_calls[0].arguments == {"path": "a.py"}
    assert fake.chat([]).content == "done"
    assert fake.calls[0][0]["content"] == "go"
    with pytest.raises(ModelError, match="exhausted"):
        fake.chat([])


def test_tool_call_json_with_raw_newlines_and_escaped_quotes_is_recovered() -> None:
    escaped_quote = "\\'"  # backslash + quote, as small models write it
    content = (
        '```json\n{"name": "read_file", "arguments": {"path": "a'
        + escaped_quote
        + 's.py", "note": "line1\nline2"}}\n```'
    )
    reply = parse_reply(completion({"content": content}), {"read_file"})
    assert reply.tool_calls[0].arguments == {"path": "a's.py", "note": "line1\nline2"}


def test_broken_tool_call_for_a_known_tool_becomes_an_error() -> None:
    reply = parse_reply(completion({"content": '{"name": "read_file", "arguments": {"path": }}'}), {"read_file"})
    assert reply.tool_calls[0].name == "read_file" and "not valid JSON" in str(reply.tool_calls[0].error)
