import json
from collections.abc import Callable
from itertools import pairwise
from typing import Any

import httpx
import httpx2
import pytest
from langchain_anthropic import ChatAnthropic
from langchain_core.exceptions import ModelError
from langchain_core.messages import AIMessage
from langchain_ollama import ChatOllama
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from harness.clients import retry_after
from harness.config import Config, ModelConfig
from harness.models import (
    CACHE_SYSTEM_PROMPT,
    MissingKeyError,
    RateLimited,
    chat_model,
    role_model,
    worker_and_reviewer,
)
from harness.repair import argument_error, repaired
from harness.tools.files import WriteArgs

KEYS = {"ANTHROPIC_API_KEY": "a-key", "OPENROUTER_API_KEY": "o-key", "LOCAL_KEY": "l-key"}


def test_anthropic_caches_the_system_prompt() -> None:
    model = chat_model(ModelConfig(provider="anthropic", model="claude-x", max_tokens=900), KEYS)
    assert isinstance(model, ChatAnthropic)
    assert model.model == "claude-x" and model.max_tokens == 900
    assert model.anthropic_api_key.get_secret_value() == "a-key"
    assert model.model_kwargs == CACHE_SYSTEM_PROMPT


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
    assert isinstance(model, ChatOllama)
    assert model.model == "harness-coder" and model.num_predict == 700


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
    assert isinstance(judge, ChatOllama) and judge.model == "small"


def test_a_reviewer_without_a_table_shares_the_workers_client() -> None:
    worker, reviewer = worker_and_reviewer(Config(), reviewed=True)
    assert worker.name == "harness-coder" and reviewer is None  # `run_job` then reviews with the worker's


def test_a_reviewer_with_a_table_gets_its_own_client_only_when_work_is_reviewed() -> None:
    own = Config(models={"worker": ModelConfig(), "reviewer": ModelConfig(model="other")})
    _, reviewer = worker_and_reviewer(own, reviewed=True)
    assert reviewer is not None and reviewer.name == "other"
    assert worker_and_reviewer(own, reviewed=False)[1] is None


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
    def ask(handler: Handler, **config: Any) -> AIMessage:
        monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", lambda _, request: handler(request))
        return chat_model(ModelConfig(**{**OPENAI, **config}), KEYS).invoke("x")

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


def test_client_errors_are_not_retried(ask: Ask) -> None:
    attempts = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        attempts.append(request)
        return httpx2.Response(404, text="model not found")

    with pytest.raises(ModelError, match="404"):
        ask(handler)
    assert len(attempts) == 1


def test_unreachable_server_raises_model_error(ask: Ask, clock: Clock) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused")

    with pytest.raises(ModelError, match="cannot reach http://box/v1"):
        ask(handler)
    assert clock.sleeps == [1.0, 2.0]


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


@pytest.fixture
def ask_ollama(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> Callable[..., AIMessage]:
    def ask(handler: Callable[[httpx.Request], httpx.Response], **config: Any) -> AIMessage:
        monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda _, request: handler(request))
        return chat_model(ModelConfig(**config), KEYS).invoke("x")

    return ask


@pytest.mark.parametrize("base_url", [None, "http://localhost:11434", "http://localhost:11434/v1"])
def test_ollama_keeps_text_arguments_that_hold_json(ask_ollama: Ask, base_url: str | None) -> None:
    arguments = {"path": "a.json", "content": '{"a": 1}'}

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://localhost:11434/api/chat"
        calls = [{"function": {"name": "write_file", "arguments": arguments}}]
        return ollama_answer({"tool_calls": calls})

    reply = ask_ollama(handler, base_url=base_url)
    assert reply.tool_calls[0]["args"] == arguments
    assert reply.usage_metadata is not None and reply.usage_metadata["input_tokens"] == 7


def test_ollama_failures_are_model_errors(ask_ollama: Ask, clock: Clock) -> None:
    def refuse(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(ModelError, match="cannot reach http://localhost:11434/v1"):
        ask_ollama(refuse)
    assert clock.sleeps == [1.0, 2.0]
    with pytest.raises(ModelError, match="404"):
        ask_ollama(lambda _: httpx.Response(404, text="model not found"))
    with pytest.raises(RateLimited, match="over max_wait_s"):
        ask_ollama(lambda _: httpx.Response(429, text="slow down"), max_wait_s=1)


def ollama_answer(message: dict[str, Any]) -> httpx.Response:
    done = {"done": True, "done_reason": "stop", "prompt_eval_count": 7, "eval_count": 3}
    return httpx.Response(200, json={"model": "m", "message": {"role": "assistant", "content": "", **message}, **done})


@pytest.mark.parametrize(("key_env", "sent"), [("LOCAL_KEY", "Bearer l-key"), (None, None)])
def test_ollama_sends_a_configured_key(ask_ollama: Ask, key_env: str | None, sent: str | None) -> None:
    seen: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("authorization"))
        return ollama_answer({"content": "ok"})

    ask_ollama(handler, api_key_env=key_env)
    assert seen == [sent]


def test_ollama_waits_as_long_as_retry_after_says(ask_ollama: Ask, clock: Clock) -> None:
    responses = iter([httpx.Response(429, headers={"Retry-After": "7"}), ollama_answer({"content": "ok"})])
    assert ask_ollama(lambda _: next(responses)).content == "ok"
    assert clock.sleeps == [7.0]
