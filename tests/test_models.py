import pytest
from langchain_anthropic import ChatAnthropic
from langchain_ollama import ChatOllama
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from harness.config import Config, ModelConfig
from harness.models import CACHE_SYSTEM_PROMPT, MissingKeyError, chat_model, role_model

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
