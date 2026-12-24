"""Chat models: one per role, built from `harness.toml`. The only place a model client is made."""

import email.utils
import json
import os
import time
from collections.abc import Callable, Iterator, Mapping
from typing import Any

import httpx
from langchain_anthropic import ChatAnthropic
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.exceptions import ModelConnectionError, ModelError, ModelTimeoutError
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatResult
from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_ollama import ChatOllama
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from harness.config import Config, ModelConfig, Role

CACHE_SYSTEM_PROMPT = {"cache_control": {"type": "ephemeral"}}
"""Anthropic caches the prompt up to its last block, so the system prompt and guides are read from cache."""
NO_KEY = "not-needed"
"""OpenAI-compatible servers without authentication (LM Studio, vLLM ...) still need some key for the client."""


RETRIES = 2
RATE_LIMIT_RETRIES = 5
RATE_LIMIT_BACKOFF_S = 5.0
"""Without a Retry-After header, a 429 waits 5, 10, 20, 40, 80 seconds before giving up."""


class MissingKeyError(RuntimeError):
    """A hosted provider's API key is not set."""


class RateLimited(ModelError):
    """The provider's rate limit needs a longer wait than allowed (a daily cap): pause and resume later."""


def retry_after(headers: Mapping[str, str], now: Callable[[], float] = time.time) -> float | None:
    """Seconds the server asks to wait, from a Retry-After header in seconds or as an HTTP date."""
    value = headers.get("retry-after", "").strip()
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return max(0.0, when.timestamp() - now())


class Patient(BaseChatModel):
    """Waits out rate limits and short failures; every other failure is raised as a `ModelError`.

    It sits in the model and not in the agent, because the reviewer, handoff notes and `harness ping` need it too.
    """

    endpoint: str
    max_wait_s: float

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        attempt = rate_limited = 0
        while True:
            try:
                return super()._generate(messages, stop, run_manager, **kwargs)  # type: ignore[safe-super]
            except Exception as exc:  # the clients raise many types, also for an answer they cannot read
                status = getattr(exc, "status_code", 0)
                asked = retry_after(getattr(getattr(exc, "response", None), "headers", {}))
                if status == 429:  # rate limited: wait as long as the provider asks, within limits
                    wait = asked or RATE_LIMIT_BACKOFF_S * 2**rate_limited
                    if wait > self.max_wait_s:
                        raise RateLimited(
                            f"rate limit: asked to wait {wait:.0f}s, over max_wait_s ({self.max_wait_s:.0f})"
                        ) from exc
                    if rate_limited >= RATE_LIMIT_RETRIES:
                        raise RateLimited(
                            f"rate limit: still limited after {rate_limited} retries ({str(exc)[:300]})"
                        ) from exc
                    rate_limited += 1
                else:
                    if status >= 500:
                        error, wait = f"HTTP {status}: {str(exc)[:300]}", min(asked or 2.0**attempt, self.max_wait_s)
                    elif isinstance(exc, UNREACHABLE):
                        error, wait = f"cannot reach {self.endpoint}: {exc}", 2.0**attempt
                    elif status >= 400:
                        raise ModelError(f"HTTP {status}: {str(exc)[:300]}") from exc
                    else:
                        raise ModelError(f"unexpected response: {type(exc).__name__}: {str(exc)[:300]}") from exc
                    if attempt >= RETRIES:
                        raise ModelError(error) from exc
                    attempt += 1
            time.sleep(wait)
            if self.rate_limiter:
                self.rate_limiter.acquire(blocking=True)


UNREACHABLE = (ModelConnectionError, ModelTimeoutError, ConnectionError, httpx.TransportError)


class PatientAnthropic(Patient, ChatAnthropic):
    """Claude, through Anthropic's own API."""


class PatientOllama(Patient, ChatOllama):
    def _create_chat_stream(self, *args: Any, **kwargs: Any) -> Iterator[Any]:
        """As one JSON text the arguments stay as they are; else text that holds JSON, such as a file, is parsed."""
        part: Any
        for part in super()._create_chat_stream(*args, **kwargs):
            for call in part["message"].get("tool_calls") or []:
                call["function"]["arguments"] = json.dumps(dict(call["function"]["arguments"]))
            yield part


class PatientOpenAI(Patient, ChatOpenAI):
    def _create_chat_result(self, response: Any, generation_info: dict[str, Any] | None = None) -> ChatResult:
        """Arguments that are not JSON text of an object would end the run; this way the agent reads the error."""
        for choice in getattr(response, "choices", None) or []:
            for call in choice.message.tool_calls or []:
                call.function.arguments = _object_text(call.function.arguments)
        return super()._create_chat_result(response, generation_info)


def _object_text(arguments: Any) -> str:
    try:
        value = json.loads(arguments, strict=False) if isinstance(arguments, str) else arguments
    except json.JSONDecodeError:
        return str(arguments)
    return json.dumps(value if isinstance(value, dict) else {"arguments": value} if value else {})


def chat_model(config: ModelConfig, env: Mapping[str, str] = os.environ) -> BaseChatModel:
    """The LangChain chat model for one model table. Keys come from the environment only."""
    key, key_env = config.api_key(env), config.key_env()
    if key_env and not key:
        raise MissingKeyError(f"{config.provider} model '{config.model}' needs an API key: set {key_env}")
    rpm = config.requests_per_minute
    limiter = InMemoryRateLimiter(requests_per_second=rpm / 60, max_bucket_size=1) if rpm else None
    if limiter:
        limiter.available_tokens = 1  # the first request does not wait
    if config.provider == "anthropic":
        return PatientAnthropic(
            name=config.model,
            endpoint=config.url(),
            max_wait_s=config.max_wait_s,
            max_retries=0,  # `Patient` retries
            model_name=config.model,
            api_key=SecretStr(key or ""),
            base_url=config.base_url,
            temperature=config.temperature,
            max_tokens_to_sample=config.max_tokens,
            timeout=config.timeout_s,
            rate_limiter=limiter,
            model_kwargs=CACHE_SYSTEM_PROMPT,
            stop=None,
        )
    if config.provider == "ollama":
        return PatientOllama(
            name=config.model,
            endpoint=config.url(),
            max_wait_s=config.max_wait_s,
            model=config.model,
            base_url=config.url().removesuffix("/v1"),  # Ollama's own API, next to its OpenAI-compatible one
            temperature=config.temperature,
            num_predict=config.max_tokens,
            client_kwargs={"timeout": config.timeout_s},
            rate_limiter=limiter,
        )
    return PatientOpenAI(
        name=config.model,
        endpoint=config.url(),
        max_wait_s=config.max_wait_s,
        max_retries=0,  # `Patient` retries
        model=config.model,
        base_url=config.url(),
        api_key=SecretStr(key or NO_KEY),
        temperature=config.temperature,
        extra_body={"max_tokens": config.max_tokens},  # servers such as LM Studio ignore `max_completion_tokens`
        use_responses_api=False,
        timeout=config.timeout_s,
        rate_limiter=limiter,
    )


def role_model(config: Config, role: Role, env: Mapping[str, str] = os.environ) -> BaseChatModel:
    """The chat model for a role; a role without its own table uses the worker's."""
    return chat_model(config.model(role), env)


def worker_and_reviewer(config: Config) -> tuple[BaseChatModel, BaseChatModel]:
    """Without its own table the reviewer shares the worker's client, and so its `requests_per_minute`."""
    worker = role_model(config, "worker")
    return worker, role_model(config, "reviewer") if "reviewer" in config.models else worker
