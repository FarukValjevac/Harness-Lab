"""Chat models: one per role, built from `harness.toml`. The only place a model client is made."""

import os
from collections.abc import Collection, Mapping

from langchain_core.exceptions import ModelConnectionError, ModelRateLimitError
from langchain_core.language_models import BaseChatModel
from langchain_core.rate_limiters import InMemoryRateLimiter
from pydantic import SecretStr

from harness.config import Config, ModelConfig, Part, Role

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


def chat_model(config: ModelConfig, env: Mapping[str, str] = os.environ) -> BaseChatModel:
    """The LangChain chat model for one model table. Keys come from the environment only."""
    key, key_env = config.api_key(env), config.key_env()
    if key_env and not key:
        raise MissingKeyError(f"{config.provider} model '{config.model}' needs an API key: set {key_env}")
    from harness.clients import PatientAnthropic, PatientOpenAI  # slow: loads the providers' SDKs

    rpm = config.requests_per_minute
    limiter = InMemoryRateLimiter(requests_per_second=rpm / 60, max_bucket_size=1) if rpm else None
    if limiter:
        limiter.available_tokens = 1  # the first request does not wait
    if config.provider == "anthropic":
        return PatientAnthropic(
            name=config.model,
            endpoint=config.endpoint(),
            key=SecretStr((key or "").strip()),
            max_wait_s=config.max_wait_s,
            max_retries=0,  # `Patient` retries
            model_name=config.model,
            api_key=SecretStr(key or ""),
            base_url=config.url().removesuffix("/v1"),  # the client adds it; without a URL it asks the environment
            effort=config.effort,
            max_tokens_to_sample=config.max_tokens,
            timeout=config.timeout_s,
            rate_limiter=limiter,
            model_kwargs=CACHE_SYSTEM_PROMPT,
            stop=None,
        )
    return PatientOpenAI(
        name=config.model,
        endpoint=config.endpoint(),
        key=SecretStr((key or "").strip()),
        max_wait_s=config.max_wait_s,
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


def session_models(
    config: Config, parts: Collection[Part]
) -> tuple[BaseChatModel, BaseChatModel | None, BaseChatModel | None]:
    """The worker's, the reviewer's and the screener's model.

    One of the last two is None when its part is not among `parts` or it has no table of its own.
    """

    def own(role: Role, part: Part) -> BaseChatModel | None:
        return role_model(config, role) if part in parts and role in config.models else None

    return role_model(config, "worker"), own("reviewer", "Reviewer"), own("screener", "Screener")
