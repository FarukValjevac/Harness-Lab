import hashlib
import json
from collections.abc import Callable, Iterable, Iterator
from itertools import pairwise, repeat
from pathlib import Path
from typing import Any

import httpx
import httpx2
import pytest
from langchain_anthropic import ChatAnthropic
from langchain_core.exceptions import ModelAPIError, ModelError, ModelTimeoutError
from langchain_core.messages import AIMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from harness.agent import run_agent
from harness.clients import retry_after
from harness.config import Config, ModelConfig, Part, Role
from harness.models import (
    CACHE_SYSTEM_PROMPT,
    MissingKeyError,
    RateLimited,
    Unavailable,
    chat_model,
    role_model,
    session_models,
)
from harness.parts import ContextReset, Guides, ToolRepair, TrimHistory
from harness.parts.tool_repair import argument_error, repaired
from harness.tools.files import Workspace, WriteArgs, file_tools

KEYS = {"ANTHROPIC_API_KEY": "a-key", "OPENROUTER_API_KEY": "o-key", "LOCAL_KEY": "l-key"}


def test_anthropic_caches_the_system_prompt() -> None:
    model = chat_model(ModelConfig(provider="anthropic", model="claude-x", max_tokens=900), KEYS)
    assert isinstance(model, ChatAnthropic)
    assert model.model == "claude-x" and model.max_tokens == 900
    assert model.anthropic_api_key.get_secret_value() == "a-key"
    assert model.model_kwargs == CACHE_SYSTEM_PROMPT


@pytest.mark.parametrize("variable", ["ANTHROPIC_BASE_URL", "ANTHROPIC_API_URL"])
@pytest.mark.parametrize(
    ("base_url", "used"),
    [
        (None, "https://api.anthropic.com/v1/messages"),
        ("https://gateway.example/claude", "https://gateway.example/claude/v1/messages"),
        ("https://gateway.example/claude/v1", "https://gateway.example/claude/v1/messages"),
    ],
)
def test_claude_is_called_at_the_configured_address_whatever_the_environment_says(
    monkeypatch: pytest.MonkeyPatch, variable: str, base_url: str | None, used: str
) -> None:
    monkeypatch.setenv(variable, "https://proxy.example")
    claude, urls = Claude([text("ok")]), []

    def handler(_: Any, request: httpx2.Request) -> httpx2.Response:
        urls.append(str(request.url))
        return claude(request)

    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", handler)
    config = ModelConfig(provider="anthropic", model="claude-x", base_url=base_url)
    chat_model(config, KEYS).invoke("x")
    assert urls == [used] and used.startswith(config.endpoint())


def test_openrouter_uses_its_endpoint_and_key() -> None:
    model = chat_model(ModelConfig(provider="openrouter", model="vendor/model"), KEYS)
    assert isinstance(model, ChatOpenAI)
    assert model.model_name == "vendor/model"
    assert model.openai_api_base == "https://openrouter.ai/api/v1"
    assert isinstance(model.openai_api_key, SecretStr) and model.openai_api_key.get_secret_value() == "o-key"


def test_openai_compatible_uses_base_url_and_its_own_key_variable() -> None:
    config = ModelConfig(
        provider="openai-compatible", model="m", base_url="http://box:1234/v1", api_key_env="LOCAL_KEY"
    )
    model = chat_model(config, KEYS)
    assert isinstance(model, ChatOpenAI)
    assert model.openai_api_base == "http://box:1234/v1"
    assert isinstance(model.openai_api_key, SecretStr) and model.openai_api_key.get_secret_value() == "l-key"


def test_openai_compatible_without_a_key_variable_needs_no_key() -> None:
    model = chat_model(ModelConfig(provider="openai-compatible", model="m", base_url="http://box/v1"), {})
    assert isinstance(model, ChatOpenAI)


def test_ollama_runs_locally_without_a_key() -> None:
    model = chat_model(ModelConfig(provider="ollama", model="harness-coder", max_tokens=700), {})
    assert isinstance(model, ChatOpenAI)
    assert model.model_name == "harness-coder" and model.openai_api_base == "http://localhost:11434/v1"


@pytest.mark.parametrize(
    ("config", "variable"),
    [
        (ModelConfig(provider="anthropic", model="claude-x"), "ANTHROPIC_API_KEY"),
        (ModelConfig(provider="openrouter", model="vendor/model"), "OPENROUTER_API_KEY"),
        (ModelConfig(provider="openai-compatible", model="m", base_url="http://x/v1", api_key_env="MY_KEY"), "MY_KEY"),
    ],
)
def test_a_missing_key_names_the_variable(config: ModelConfig, variable: str) -> None:
    with pytest.raises(MissingKeyError, match=variable):
        chat_model(config, {})


def test_requests_per_minute_sets_a_rate_limiter() -> None:
    assert chat_model(ModelConfig(requests_per_minute=30), {}).rate_limiter is not None
    assert chat_model(ModelConfig(), {}).rate_limiter is None


def test_a_role_without_a_table_falls_back_to_the_worker() -> None:
    config = Config(
        models={
            "worker": ModelConfig(provider="ollama", model="small"),
            "reviewer": ModelConfig(provider="anthropic", model="claude-x"),
        }
    )
    assert isinstance(role_model(config, "reviewer", KEYS), ChatAnthropic)
    judge = role_model(config, "judge", KEYS)
    assert isinstance(judge, ChatOpenAI) and judge.model_name == "small"


def test_a_role_of_a_part_without_a_table_shares_the_workers_client() -> None:
    worker, reviewer, screener = session_models(Config(), ["Reviewer", "Screener"])
    assert worker.name == "harness-coder"
    assert reviewer is None and screener is None  # `run_session` then uses the worker's


@pytest.mark.parametrize(("role", "part"), [("reviewer", "Reviewer"), ("screener", "Screener")])
def test_a_role_with_a_table_gets_its_own_client_only_when_its_part_is_in_use(role: Role, part: Part) -> None:
    own = Config(models={"worker": ModelConfig(), role: ModelConfig(model="other")})
    _, *others = session_models(own, [part])
    assert [model.name for model in others if model] == ["other"]
    assert session_models(own, ["Budget"])[1:] == (None, None)


# What goes over the wire. The clients are real; only the transport under them is replaced.

Handler = Callable[[httpx2.Request], httpx2.Response]
OPENAI: dict[str, Any] = {"provider": "openai-compatible", "base_url": "http://box/v1"}


def completion(message: dict[str, Any]) -> httpx2.Response:
    usage = {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10}
    return httpx2.Response(200, json={"choices": [{"message": {"role": "assistant", **message}}], "usage": usage})


def ok(_: httpx2.Request) -> httpx2.Response:
    return completion({"content": "ok"})


def tool_call(name: str, arguments: Any) -> dict[str, Any]:
    return {"id": "c1", "type": "function", "function": {"name": name, "arguments": arguments}}


class Clock:
    """A fake clock that only moves when the client sleeps, so waits can be checked exactly."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(round(seconds, 2))
        self.now += seconds


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr("time.sleep", clock.sleep)
    monkeypatch.setattr("time.monotonic", lambda: clock.now)
    return clock


@pytest.fixture
def ask(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> Callable[..., AIMessage]:
    def ask(handler: Handler, env: dict[str, str] = KEYS, **config: Any) -> AIMessage:
        monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", lambda _, request: handler(request))
        return chat_model(ModelConfig(**{**OPENAI, **config}), env).invoke("x")

    return ask


Ask = Callable[..., AIMessage]


def test_parses_tool_calls_and_usage(ask: Ask) -> None:
    calls = [tool_call("read_file", '{"path": "a.py"}')]
    reply = ask(lambda _: completion({"content": None, "tool_calls": calls}))
    assert reply.tool_calls[0]["name"] == "read_file"
    assert reply.tool_calls[0]["args"] == {"path": "a.py"}
    assert reply.usage_metadata is not None and reply.usage_metadata["input_tokens"] == 7


@pytest.mark.parametrize(
    ("arguments", "read"),
    [({"path": "a"}, {"path": "a"}), ("", {}), (None, {})],
)
def test_arguments_that_are_no_json_text_are_read(ask: Ask, arguments: Any, read: Any) -> None:
    reply = ask(lambda _: completion({"content": None, "tool_calls": [tool_call("read_file", arguments)]}))
    assert reply.tool_calls[0]["args"] == read


@pytest.mark.parametrize("arguments", ['"src"', "[1]", "[]", "null", "0", ["src"]])
def test_json_arguments_that_are_no_object_become_an_error(ask: Ask, arguments: Any) -> None:
    good, bad = tool_call("read_file", '{"path": "a"}'), {**tool_call("list_files", arguments), "id": "c2"}
    reply = repaired(ask(lambda _: completion({"content": None, "tool_calls": [good, bad]})), set())
    assert [c["name"] for c in reply.tool_calls] == ["read_file", "list_files"]
    assert [argument_error(reply, c) for c in reply.tool_calls] == [None, "arguments must be a JSON object"]


@pytest.mark.parametrize("body", [{"error": "boom"}, {"choices": None}, []])
def test_unexpected_response_raises_model_error(ask: Ask, body: Any) -> None:
    with pytest.raises(ModelError, match="unexpected response"):
        ask(lambda _: httpx2.Response(200, json=body))


def test_the_model_sees_a_tools_whole_schema(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Small models call tools wrong when defaults, limits or titles are missing."""
    sent: list[dict[str, Any]] = []

    def handler(_: Any, request: httpx2.Request) -> httpx2.Response:
        sent.extend(json.loads(request.read())["tools"])
        return completion({"content": "ok"})

    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", handler)
    chat_model(ModelConfig(), {}).bind_tools(file_tools(Workspace(tmp_path))).invoke("x")
    assert sent[0]["function"]["parameters"]["properties"]["max_lines"] == {
        "default": 400,
        "description": "How many lines to read",
        "maximum": 2000,
        "minimum": 1,
        "title": "Max Lines",
        "type": "integer",
    }


def test_sends_tools_and_auth_header(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def handler(_: Any, request: httpx2.Request) -> httpx2.Response:
        seen["auth"] = request.headers.get("authorization")
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.read())
        return completion({"content": "hi"})

    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", handler)
    model = chat_model(ModelConfig(provider="openrouter", model="vendor/model"), {"OPENROUTER_API_KEY": "secret"})
    assert model.bind_tools([WriteArgs]).invoke("x").content == "hi"
    assert seen["auth"] == "Bearer secret"
    assert seen["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert seen["body"]["tools"][0]["function"]["name"] == "WriteArgs"
    assert seen["body"]["max_tokens"] == 1500


def test_retries_server_errors_then_succeeds(ask: Ask, clock: Clock) -> None:
    responses = iter([httpx2.Response(503, text="busy"), completion({"content": "ok"})])
    assert ask(lambda _: next(responses)).content == "ok"
    assert clock.sleeps == [1.0]


def test_an_agent_whose_model_times_out_once_still_finishes(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> None:
    replies: Iterator[httpx2.Response | Exception] = iter(
        [httpx2.ReadTimeout("too slow"), completion({"content": "done"})]
    )

    def handler(_: Any, request: httpx2.Request) -> httpx2.Response:
        reply = next(replies)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", handler)
    result = run_agent("t", model=chat_model(ModelConfig(**OPENAI), {}), tools=[], system="s")
    assert result.ok and result.answer == "done" and result.steps == 1
    assert clock.sleeps == [1.0]


def test_client_errors_are_not_retried(ask: Ask) -> None:
    attempts = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        attempts.append(request)
        return httpx2.Response(404, text="model not found")

    with pytest.raises(ModelError, match="404"):
        ask(handler)
    assert len(attempts) == 1


def test_a_server_that_cannot_be_reached_is_unavailable(ask: Ask, clock: Clock) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused")

    with pytest.raises(Unavailable, match=r"cannot reach http://box: .*check that it runs"):
        ask(handler)
    assert clock.sleeps == [1.0, 2.0]


@pytest.mark.parametrize("config", [OPENAI, {"provider": "anthropic", "model": "claude-x", "base_url": None}])
@pytest.mark.parametrize(
    ("status", "check"),
    [
        (401, "the API key"),
        (402, "the credit"),
        (403, "what the API key may use and whether the provider refused the content of the request"),
        (404, "`model` and `base_url`"),
    ],
)
def test_an_error_that_no_request_causes_says_what_to_check(
    ask: Ask, config: dict[str, Any], status: int, check: str
) -> None:
    with pytest.raises(Unavailable, match=f"HTTP {status}: .*; check {check}"):
        ask(lambda _: httpx2.Response(status, json={"error": {"message": "no"}}), **config)


@pytest.mark.parametrize("config", [OPENAI, {"provider": "anthropic", "model": "claude-x", "base_url": None}])
@pytest.mark.parametrize(
    "answer", [400, 413, 422, 500, 503, httpx2.ReadTimeout("too slow"), {"choices": None}], ids=str
)
def test_an_error_that_the_request_may_cause_is_not_unavailable(
    ask: Ask, clock: Clock, config: dict[str, Any], answer: Any
) -> None:
    def handler(_: httpx2.Request) -> httpx2.Response:
        if isinstance(answer, Exception):
            raise answer
        return httpx2.Response(answer, text="no") if isinstance(answer, int) else httpx2.Response(200, json=answer)

    with pytest.raises(ModelError) as raised:
        ask(handler, **config)
    if isinstance(answer, Exception):
        expected: type[ModelError] = ModelTimeoutError
    else:
        expected = ModelAPIError if answer in (500, 503) else ModelError
    assert type(raised.value) is expected


@pytest.mark.parametrize("status", [401, 429, 503])
def test_a_key_quoted_in_an_error_is_redacted_before_the_cut(ask: Ask, status: int) -> None:
    key = "gsk-0123456789"
    error = {"error": {"message": "x" * 275 + key}}  # the cut at 300 characters falls inside the key

    with pytest.raises(ModelError) as raised:
        openrouter = {"provider": "openrouter", "base_url": None, "max_wait_s": 1000}
        ask(lambda _: httpx2.Response(status, json=error), env={"OPENROUTER_API_KEY": key}, **openrouter)
    text = str(raised.value)
    assert "gsk" not in text and "xxx[redact" in text and "[redacted]" not in text


ANTHROPIC = {"provider": "anthropic", "model": "claude-x", "base_url": None}
OPENROUTER = {"provider": "openrouter", "base_url": None}


@pytest.mark.parametrize(
    ("config", "answer", "shown"),
    [
        (ANTHROPIC, httpx2.ConnectError("refused gsk-0123456789"), "cannot reach .*refused"),
        (ANTHROPIC, httpx2.Response(401, json={"error": {"message": "bad key gsk-0123456789"}}), "HTTP 401: .*bad key"),
        (OPENROUTER, httpx2.Response(200, json={"error": "bad key gsk-0123456789"}), "unexpected response: .*bad key"),
    ],
    ids=["unreachable", "refused", "unexpected"],
)
def test_no_error_shows_the_key(
    ask: Ask, config: dict[str, Any], answer: httpx2.Response | Exception, shown: str
) -> None:
    def handler(_: httpx2.Request) -> httpx2.Response:
        if isinstance(answer, Exception):
            raise answer
        return answer

    key = "gsk-0123456789"
    with pytest.raises(ModelError, match=rf"{shown} \[redacted\]") as raised:
        ask(handler, env={"ANTHROPIC_API_KEY": key, "OPENROUTER_API_KEY": key}, **config)
    assert "gsk" not in str(raised.value)


def test_requests_are_spaced_to_the_per_minute_limit(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> None:
    sent: list[float] = []

    def handler(_: Any, request: httpx2.Request) -> httpx2.Response:
        sent.append(clock.now)
        return ok(request)

    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", handler)
    model = chat_model(ModelConfig(**OPENAI, requests_per_minute=30), {})
    for _ in range(3):
        model.invoke("x")
    assert sent == pytest.approx([0.0, 2.0, 4.0], abs=0.25)
    assert min(later - earlier for earlier, later in pairwise(sent)) >= 1.99


def test_no_spacing_without_a_per_minute_limit(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> None:
    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", lambda _, request: ok(request))
    model = chat_model(ModelConfig(**OPENAI), {})
    model.invoke("x")
    model.invoke("x")
    assert clock.sleeps == []


def test_rate_limit_waits_as_long_as_retry_after_says(ask: Ask, clock: Clock) -> None:
    responses = iter(
        [httpx2.Response(429, headers={"Retry-After": "7"}, text="slow down"), completion({"content": "ok"})]
    )
    assert ask(lambda _: next(responses)).content == "ok"
    assert clock.sleeps == [7.0]


def test_rate_limit_without_retry_after_backs_off_then_gives_up(ask: Ask, clock: Clock) -> None:
    with pytest.raises(RateLimited, match="still limited after 5 retries"):
        ask(lambda _: httpx2.Response(429, text="slow down"), max_wait_s=1000)
    assert clock.sleeps == [5.0, 10.0, 20.0, 40.0, 80.0]


@pytest.mark.parametrize("config", [OPENAI, {"provider": "anthropic", "model": "claude-x", "base_url": None}])
def test_a_daily_cap_raises_rate_limited_instead_of_waiting(ask: Ask, clock: Clock, config: dict[str, Any]) -> None:
    attempts = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        attempts.append(request)
        return httpx2.Response(429, headers={"Retry-After": "3600"}, text="daily limit reached")

    with pytest.raises(RateLimited, match="asked to wait 3600s"):
        ask(handler, max_wait_s=120, **config)
    assert len(attempts) == 1 and clock.sleeps == []


def test_retry_after_accepts_seconds_and_http_dates() -> None:
    def headers(value: str) -> httpx.Headers:
        return httpx.Headers({"Retry-After": value})

    assert retry_after(headers("12")) == 12.0
    assert retry_after(headers("Wed, 21 Oct 2015 07:28:30 GMT"), now=lambda: 1445412480.0) == 30.0
    assert retry_after(headers("soon")) is None
    assert retry_after(httpx.Headers()) is None


class Claude:
    """Anthropic's API as far as it is strict: no temperature, and thinking only after what it was signed with."""

    def __init__(self, *replies: list[dict[str, Any]], tokens: Iterable[int] = repeat(10)) -> None:
        self.replies = iter(replies)
        self.tokens = iter(tokens)
        self.sent: list[dict[str, Any]] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.read())
        assert "temperature" not in body
        for i, message in enumerate(body["messages"]):
            for block in message["content"] if isinstance(message["content"], list) else []:
                assert block.get("signature") in (None, self.signature(body, i)), "the history was changed"
        self.sent.append(body)
        thinking = {"type": "thinking", "thinking": "", "signature": self.signature(body, len(body["messages"]))}
        content = [thinking, *next(self.replies)]
        usage = {"input_tokens": next(self.tokens), "output_tokens": 5}
        head = {"id": "m1", "type": "message", "role": "assistant", "model": "claude-x"}
        stop = "tool_use" if content[-1]["type"] == "tool_use" else "end_turn"
        return httpx2.Response(200, json={**head, "content": content, "stop_reason": stop, "usage": usage})

    @staticmethod
    def signature(body: dict[str, Any], length: int) -> str:
        before = body.get("system"), body.get("tools"), body["messages"][:length]
        return hashlib.sha256(json.dumps(before).encode()).hexdigest()


@tool
def look() -> str:
    """Look around."""
    return "nothing"


def use(call_id: str) -> dict[str, Any]:
    return {"type": "tool_use", "id": call_id, "name": "look", "input": {}}


def text(words: str) -> dict[str, Any]:
    return {"type": "text", "text": words}


def test_claude_gets_its_history_back_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    claude = Claude([text("word " * 1_000), use("a")], [use("b")], [text("done")])
    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", lambda _, request: claude(request))
    model = chat_model(ModelConfig(provider="anthropic", effort="low"), KEYS)
    parts = [TrimHistory(), Guides(text="Look first."), ToolRepair()]
    result = run_agent("t", model=model, tools=[look], system="s", parts=parts)
    assert (result.status, result.answer) == ("done", "done"), result.reason
    first = claude.sent[2]["messages"][1]["content"]
    assert [block["type"] for block in first] == ["thinking", "text", "tool_use"]
    assert first[1]["text"].strip() == ("word " * 1_000).strip()
    assert len(claude.sent) == 3 and claude.sent[0]["output_config"] == {"effort": "low"}


def test_claude_writes_the_handoff_note_on_its_unchanged_history(monkeypatch: pytest.MonkeyPatch) -> None:
    claude = Claude([use("a")], [text("word " * 1_000), use("b")], [text("half done")], tokens=[10, 90, 90])
    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", lambda _, request: claude(request))
    model = chat_model(ModelConfig(provider="anthropic"), KEYS)
    parts = [TrimHistory(), Guides(text="Look first."), ContextReset(model, 80), ToolRepair()]
    result = run_agent("t", model=model, tools=[look], system="s", parts=parts)
    assert (result.status, result.answer) == ("reset", "half done")


def test_a_refusal_is_an_error_and_not_an_empty_reply(ask: Ask) -> None:
    head = {"id": "m1", "type": "message", "role": "assistant", "model": "claude-x", "stop_reason": "refusal"}
    refused = {**head, "content": [], "usage": {"input_tokens": 5, "output_tokens": 0}}
    with pytest.raises(ModelError, match="refused the request"):
        ask(lambda _: httpx2.Response(200, json=refused), **ANTHROPIC)


@pytest.mark.parametrize(
    "message",
    [
        "Your credit balance is too low to access the Anthropic API.",
        "You have reached your specified API usage limits.",
    ],
)
def test_used_up_credits_are_unavailable(ask: Ask, message: str) -> None:
    error = {"type": "error", "error": {"type": "invalid_request_error", "message": message}}
    with pytest.raises(Unavailable, match="check the credit of the account"):
        ask(lambda _: httpx2.Response(400, json=error), **ANTHROPIC)


def test_effort_is_only_for_claude() -> None:
    with pytest.raises(ValueError, match="effort works only with"):
        ModelConfig(effort="low")


def test_a_message_about_the_server_names_no_password() -> None:
    model = chat_model(ModelConfig(provider="openai-compatible", model="m", base_url="http://me:s3cret@box/v1"), {})
    fields = model.model_dump()
    assert (fields["endpoint"], fields["openai_api_base"]) == ("http://box", "http://me:s3cret@box/v1")
