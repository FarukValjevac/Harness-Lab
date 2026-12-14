"""Chat models: one per role, built from `harness.toml`. The only place a model client is made."""

import os
from collections.abc import Mapping

from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_ollama import ChatOllama
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from harness.config import Config, ModelConfig, Role

CACHE_SYSTEM_PROMPT = {"cache_control": {"type": "ephemeral"}}
"""Anthropic caches the prompt up to its last block, so the system prompt and guides are read from cache."""
NO_KEY = "not-needed"
"""OpenAI-compatible servers without authentication (LM Studio, vLLM ...) still need some key for the client."""


class MissingKeyError(RuntimeError):
    """A hosted provider's API key is not set."""


def chat_model(config: ModelConfig, env: Mapping[str, str] = os.environ) -> BaseChatModel:
    """The LangChain chat model for one model table. Keys come from the environment only."""
    key, key_env = config.api_key(env), config.key_env()
    if key_env and not key:
        raise MissingKeyError(f"{config.provider} model '{config.model}' needs an API key: set {key_env}")
    rpm = config.requests_per_minute
    limiter = InMemoryRateLimiter(requests_per_second=rpm / 60, max_bucket_size=1) if rpm else None
    if config.provider == "anthropic":
        return ChatAnthropic(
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
        return ChatOllama(
            model=config.model,
            base_url=config.base_url,
            temperature=config.temperature,
            num_predict=config.max_tokens,
            client_kwargs={"timeout": config.timeout_s},
            rate_limiter=limiter,
        )
    return ChatOpenAI(
        model=config.model,
        base_url=config.url(),
        api_key=SecretStr(key or NO_KEY),
        temperature=config.temperature,
        max_completion_tokens=config.max_tokens,
        timeout=config.timeout_s,
        rate_limiter=limiter,
    )


def role_model(config: Config, role: Role, env: Mapping[str, str] = os.environ) -> BaseChatModel:
    """The chat model for a role; a role without its own table uses the worker's."""
    return chat_model(config.model(role), env)
