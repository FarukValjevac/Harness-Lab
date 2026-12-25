"""Chat models: one per role, built from `harness.toml`. The only place a model client is made."""

import os
from collections.abc import Mapping

from langchain_core.exceptions import ModelConnectionError, ModelRateLimitError
from langchain_core.language_models import BaseChatModel
from langchain_core.rate_limiters import InMemoryRateLimiter
from pydantic import SecretStr

from harness.config import Config, ModelConfig, Role
from harness.stop import Stop

CACHE_SYSTEM_PROMPT = {"cache_control": {"type": "ephemeral"}}
"""Anthropic caches the prompt up to its last block, so the system prompt and guides are read from cache."""
NO_KEY = "not-needed"
"""OpenAI-compatible servers without authentication (Ollama, LM Studio ...) still need some key for the client."""


class MissingKeyError(RuntimeError):
    """A hosted provider's API key is not set."""


class RateLimited(ModelRateLimitError):
    """The provider's rate limit needs a longer wait than allowed (a daily cap): pause and resume later."""


class Unavailable(ModelConnectionError):
    """No call can succeed until a person changes something: no server, or it refuses the key, account or model.

    LangChain's type for a model that cannot be reached, so the parts know it too.
    """


class RateLimiter(InMemoryRateLimiter):
    """LangChain's, shared by every thread that uses the model, with a wait that can be ended."""

    def __init__(self, requests_per_minute: float, stopped: Stop) -> None:
        super().__init__(requests_per_second=requests_per_minute / 60, max_bucket_size=1)
        self.available_tokens = 1  # the first request does not wait
        self.stopped = stopped

    def acquire(self, *, blocking: bool = True) -> bool:
        while not super().acquire(blocking=False):
            if not blocking:
                return False
            self.stopped.wait(self.check_every_n_seconds)
        return True


def chat_model(config: ModelConfig, env: Mapping[str, str] = os.environ) -> BaseChatModel:
    """The LangChain chat model for one model table. Keys come from the environment only."""
    key, key_env = config.api_key(env), config.key_env()
    if key_env and not key:
        raise MissingKeyError(f"{config.provider} model '{config.model}' needs an API key: set {key_env}")
    from harness.clients import PatientAnthropic, PatientOpenAI, http_client  # slow: loads the providers' SDKs

    stopped = Stop()
    client = http_client(config.timeout_s)
    stopped.watch(client)
    rpm = config.requests_per_minute
    limiter = RateLimiter(rpm, stopped) if rpm else None
    if config.provider == "anthropic":
        return PatientAnthropic(
            name=config.model,
            endpoint=config.url(),
            key=SecretStr((key or "").strip()),
            max_wait_s=config.max_wait_s,
            stopped=stopped,
            http_client=client,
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
    return PatientOpenAI(
        name=config.model,
        endpoint=config.url(),
        key=SecretStr((key or "").strip()),
        max_wait_s=config.max_wait_s,
        stopped=stopped,
        http_client=client,
        free=config.provider == "ollama",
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


def worker_and_reviewer(config: Config, *, reviewed: bool) -> tuple[BaseChatModel, BaseChatModel | None]:
    """The reviewer's model is None when no work is reviewed or it has no table of its own."""
    own = reviewed and "reviewer" in config.models
    return role_model(config, "worker"), role_model(config, "reviewer") if own else None
