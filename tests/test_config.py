from pathlib import Path

import pytest
from pydantic import ValidationError

from harness.config import PRESETS, Config, ModelConfig, load_config


def test_defaults_to_local_ollama(tmp_path: Path) -> None:
    config = load_config(tmp_path / "missing.toml", env={})
    assert config.model().provider == "ollama"
    assert config.model().url() == "http://localhost:11434/v1"
    assert config.model().api_key(env={}) is None


def test_file_and_env_overrides_apply_to_the_worker(tmp_path: Path) -> None:
    path = tmp_path / "harness.toml"
    path.write_text('[models.worker]\nprovider = "openrouter"\nmodel = "some/model"\n')
    config = load_config(path, env={"HARNESS_MODEL": "other/model"})
    assert config.model().model == "other/model"
    assert config.model().url() == "https://openrouter.ai/api/v1"
    assert config.model().api_key(env={"OPENROUTER_API_KEY": "t"}) == "t"


def test_a_role_without_a_table_uses_the_worker(tmp_path: Path) -> None:
    path = tmp_path / "harness.toml"
    path.write_text(
        '[models.worker]\nmodel = "small"\n\n[models.reviewer]\nprovider = "anthropic"\nmodel = "claude-x"\n'
    )
    config = load_config(path, env={})
    assert config.model("reviewer").provider == "anthropic"
    assert config.model("judge").model == "small"


@pytest.mark.parametrize(
    ("provider", "url", "key_env"),
    [
        ("anthropic", "https://api.anthropic.com/v1", "ANTHROPIC_API_KEY"),
        ("openrouter", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    ],
)
def test_hosted_presets(tmp_path: Path, provider: str, url: str, key_env: str) -> None:
    config = load_config(tmp_path / "missing.toml", env={"HARNESS_PROVIDER": provider})
    assert config.model().url() == url
    assert config.model().key_env() == key_env
    assert config.model().api_key(env={key_env: "k"}) == "k"
    assert config.model().api_key(env={}) is None


def test_every_preset_is_a_valid_provider() -> None:
    for name in PRESETS:
        assert ModelConfig.model_validate({"provider": name}).url() == PRESETS[name][0]


def test_custom_server_needs_base_url() -> None:
    with pytest.raises(ValueError, match="base_url"):
        ModelConfig(provider="openai-compatible").url()
    assert ModelConfig(provider="openai-compatible", base_url="http://x/v1/").url() == "http://x/v1"


@pytest.mark.parametrize(
    "text", ['[models.worker]\nmodle = "typo"\n', '[models.wroker]\nmodel = "x"\n', '[model]\nmodel = "x"\n']
)
def test_unknown_keys_and_roles_are_rejected(tmp_path: Path, text: str) -> None:
    path = tmp_path / "harness.toml"
    path.write_text(text)
    with pytest.raises(ValidationError):
        load_config(path, env={})


def harness_table(tmp_path: Path, text: str) -> Config:
    path = tmp_path / "harness.toml"
    path.write_text(f"[harness]\n{text}\n")
    return load_config(path, env={})


def test_an_unknown_part_is_rejected_with_the_known_ones(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match=r"'Guides', 'CheckGate', 'CitationGuard', .* or 'ToolRepair'"):
        harness_table(tmp_path, 'parts = ["Guide"]')


@pytest.mark.parametrize(
    ("text", "advice"),
    [
        ("reviewer = false", r'replace reviewer with `parts = \[...\]`: name "Reviewer" there to switch it on'),
        (
            "guides = true\ncontext_reset = true",
            r'replace guides, context_reset .*: name "Guides", "ContextReset"',
        ),
        ('checks = ["ruff", "citations"]', r'take "citations" out of `checks`: "CitationGuard" in `parts'),
    ],
)
def test_v1_switches_are_rejected_with_what_to_write_instead(tmp_path: Path, text: str, advice: str) -> None:
    with pytest.raises(ValidationError, match=advice):
        harness_table(tmp_path, text)


def test_a_dollar_limit_needs_the_part_that_keeps_it(tmp_path: Path) -> None:
    assert harness_table(tmp_path, 'parts = ["Budget"]\nmax_dollars = 1').harness.max_dollars == 1
    with pytest.raises(ValidationError, match='max_dollars needs "Budget" in `parts`'):
        harness_table(tmp_path, 'parts = ["Guides"]\nmax_dollars = 1')
