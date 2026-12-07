from pathlib import Path

import pytest
from pydantic import ValidationError

from harness.config import PRESETS, ModelConfig, load_config


def test_defaults_to_local_ollama(tmp_path: Path) -> None:
    config = load_config(tmp_path / "missing.toml", env={})
    assert config.model.provider == "ollama"
    assert config.model.url() == "http://localhost:11434/v1"
    assert config.model.api_key(env={}) is None


def test_file_and_env_overrides(tmp_path: Path) -> None:
    path = tmp_path / "harness.toml"
    path.write_text('[model]\nprovider = "github"\nmodel = "openai/gpt-4.1-mini"\n')
    config = load_config(path, env={"HARNESS_MODEL": "openai/gpt-4.1"})
    assert config.model.model == "openai/gpt-4.1"
    assert config.model.url() == "https://models.github.ai/inference"
    assert config.model.api_key(env={"GITHUB_TOKEN": "t"}) == "t"


@pytest.mark.parametrize(
    ("provider", "url", "key_env"),
    [
        ("groq", "https://api.groq.com/openai/v1", "GROQ_API_KEY"),
        ("openrouter", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
        ("gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY"),
    ],
)
def test_free_hosted_presets(tmp_path: Path, provider: str, url: str, key_env: str) -> None:
    config = load_config(tmp_path / "missing.toml", env={"HARNESS_PROVIDER": provider})
    assert config.model.url() == url
    assert config.model.api_key(env={key_env: "k"}) == "k"
    assert config.model.api_key(env={}) is None


def test_every_preset_is_a_valid_provider() -> None:
    for name in PRESETS:
        assert ModelConfig.model_validate({"provider": name}).url() == PRESETS[name][0]


def test_custom_server_needs_base_url() -> None:
    with pytest.raises(ValueError, match="base_url"):
        ModelConfig(provider="openai-compatible").url()
    assert ModelConfig(provider="openai-compatible", base_url="http://x/v1/").url() == "http://x/v1"


def test_unknown_keys_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "harness.toml"
    path.write_text('[model]\nmodle = "typo"\n')
    with pytest.raises(ValidationError):
        load_config(path, env={})
