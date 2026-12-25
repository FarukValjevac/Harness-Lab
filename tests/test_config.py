import tomllib
import traceback
from pathlib import Path

import pytest
from pydantic import ValidationError

from harness.config import PRESETS, Config, HarnessConfig, Instructions, ModelConfig, Part, load_config, parse_config
from harness.parts.tools import problems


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


def test_the_screener_is_off_until_it_is_listed(tmp_path: Path) -> None:
    assert "Screener" not in load_config(tmp_path / "missing.toml", env={}).harness.parts
    assert harness_table(tmp_path, 'parts = ["Screener"]').harness.parts == ["Screener"]


def test_an_unknown_part_is_rejected_with_the_known_ones(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match=r"'Guides', 'CheckGate', 'CitationGuard', .* or 'ToolRepair'"):
        harness_table(tmp_path, 'parts = ["Guide"]')


V1 = """guides = true
checks = ["ruff", "mypy", "pytest", "imports", "citations"]
reviewer = true
context_reset = true"""


@pytest.mark.parametrize(
    ("text", "off", "checks"),
    [
        (V1, [], ["ruff", "mypy", "pytest", "imports"]),
        ("reviewer = false", ["Reviewer"], None),
        ("guides = false\ncontext_reset = true", ["Guides"], None),
        ('checks = ["ruff", "citations"]', [], ["ruff"]),
        ('checks = ["citations"]', ["CheckGate"], None),
        ("checks = []", ["CheckGate", "CitationGuard"], None),
        ('guides = true\nchecks = ["ruff"]', ["CitationGuard"], None),
        ('parts = ["Budget", "Reviewer"]\nreviewer = false', ["Reviewer"], None),
        ('parts = ["Budget", "Reviewer"]\nreviewer = true\nchecks = ["ruff"]', [], None),
    ],
)
def test_v1_settings_are_rejected_with_the_lines_to_paste(
    tmp_path: Path, text: str, off: list[Part], checks: list[str] | None
) -> None:
    with pytest.raises(ValidationError) as rejected:
        harness_table(tmp_path, text)
    [problem] = problems(rejected.value)
    what, *lines = problem.splitlines()
    assert what.startswith("harness: replace `") and "a part that is not in the list is off" in what
    pasted = tomllib.loads("\n".join(lines))
    parts = ["Budget", "Reviewer"] if text.startswith("parts") else HarnessConfig().parts
    assert pasted.pop("parts") == [part for part in parts if part not in off]
    assert pasted == ({} if checks is None else {"checks": checks})
    harness_table(tmp_path, "\n".join(lines))  # what it says to write is accepted


def test_no_checks_beside_a_parts_list_leaves_the_citations_on(tmp_path: Path) -> None:
    with pytest.raises(ValidationError) as rejected:
        harness_table(tmp_path, 'parts = ["CheckGate", "CitationGuard"]\nchecks = []')
    [problem] = problems(rejected.value)
    assert problem.endswith('\nparts = ["CitationGuard"]')


def test_every_v1_setting_is_named_at_once(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="replace `guides`, `reviewer`, `context_reset`, `checks` with"):
        harness_table(tmp_path, V1)


@pytest.mark.parametrize(("text", "where"), [("harness = 3", "harness"), ("[harness]\nchecks = 3", "harness.checks")])
def test_a_value_of_the_wrong_type_is_named(tmp_path: Path, text: str, where: str) -> None:
    path = tmp_path / "harness.toml"
    path.write_text(text)
    with pytest.raises(ValidationError) as rejected:
        load_config(path, env={})
    [problem] = problems(rejected.value)
    assert problem.startswith(f"{where}: Input should be a valid ")


def test_a_feature_needs_at_least_one_attempt(tmp_path: Path) -> None:
    assert harness_table(tmp_path, "max_attempts = 1").harness.max_attempts == 1
    with pytest.raises(ValidationError, match="max_attempts"):
        harness_table(tmp_path, "max_attempts = 0")


def test_a_dollar_limit_needs_the_part_that_keeps_it(tmp_path: Path) -> None:
    assert harness_table(tmp_path, 'parts = ["Budget"]\nmax_dollars = 1').harness.max_dollars == 1
    with pytest.raises(ValidationError, match='max_dollars needs "Budget" in `parts`'):
        harness_table(tmp_path, 'parts = ["Guides"]\nmax_dollars = 1')


@pytest.mark.parametrize(
    ("base_url", "endpoint"),
    [
        ("https://me:s3cret@box:1234/v1/", "https://box:1234"),
        ("https://s3cret@box/v1", "https://box"),
        ("https://me:pa%2Fs3cret%40@box/v1", "https://box"),
        ("https://box/v1?key=s3cret#s3cret", "https://box"),
        ("https://box/s3cret/v1", "https://box"),
        ("http://[::1]:1234/s3cret", "http://[::1]:1234"),
        (None, ""),
    ],
)
def test_the_endpoint_to_record_carries_no_credentials(base_url: str | None, endpoint: str) -> None:
    assert ModelConfig(provider="openai-compatible", base_url=base_url).endpoint() == endpoint


def test_the_endpoint_of_a_preset_is_its_full_address() -> None:
    assert ModelConfig(provider="openrouter").endpoint() == "https://openrouter.ai/api/v1"


@pytest.mark.parametrize(
    "base_url",
    [
        "http://[::1/v1",
        "https://me:pa/s3cret@box/v1",
        "https://me:12/s3cret@box/v1",
        "https://me:12?s3cret@box/v1",
        "https://me:12#s3cret@box/v1",
        "https://me:s3cret/v1",
        "me:s3cret@box/v1",
        "//me:s3cret@box/v1",
        "ftp://me:s3cret@box/v1",
        "https:///s3cret",
        "https://me:s3cret@box:port/v1",
    ],
)
def test_an_unclear_base_url_is_refused_without_quoting_it(tmp_path: Path, base_url: str) -> None:
    path = tmp_path / "harness.toml"
    path.write_text(f'[models.judge]\nbase_url = "{base_url}"\n')
    with pytest.raises(ValidationError) as rejected:
        load_config(path, env={})
    [problem] = problems(rejected.value)
    assert problem.startswith("models.judge.base_url: must be a full http:// or https:// URL")
    shown = problem + "".join(traceback.format_exception(rejected.value))
    assert base_url not in shown and "s3cret" not in shown


def test_no_wrong_setting_shows_a_password_in_the_base_url() -> None:
    with pytest.raises(ValidationError) as rejected:
        ModelConfig.model_validate({"effort": "low", "base_url": "https://me:s3cret@b"})
    assert "s3cret" not in str(rejected.value)


@pytest.mark.parametrize(
    "text", ['worker_code = ""', 'worker_research = " \\n"', "reviewer_code = []", 'reviewer_code = [""]']
)
def test_empty_instructions_are_refused(tmp_path: Path, text: str) -> None:
    path = tmp_path / "harness.toml"
    path.write_text(f"[instructions]\n{text}\n")
    with pytest.raises(ValidationError, match=f"instructions.{text.split()[0]}"):
        load_config(path, env={})


def test_instructions_can_be_replaced_one_by_one(tmp_path: Path) -> None:
    path = tmp_path / "harness.toml"
    path.write_text('[instructions]\nworker_code = "Write code."\n')
    assert load_config(path, env={}).instructions == Instructions(worker_code="Write code.")
    path.write_text('[instructions]\njudge = "Be kind."\n')
    with pytest.raises(ValidationError, match="judge"):
        load_config(path, env={})


@pytest.mark.parametrize(("text", "name"), [('[models]\nworker = "x"\n', "models.worker"), ("models = 3\n", "models")])
def test_a_value_in_place_of_a_model_table_is_named(text: str, name: str) -> None:
    with pytest.raises(ValueError, match=f"^{name}: has to be a table$"):
        parse_config(text, env={})


@pytest.mark.parametrize(
    ("base_url", "hides"),
    [
        (None, False),
        ("http://localhost:1234", False),
        ("http://localhost:1234/v1/", False),
        ("https://openrouter.ai/api/v1", False),
        ("https://api.groq.com/openai/v1", False),
        ("https://models.github.ai/inference", False),
        ("https://me:s3cret@example.com/v1", True),
        ("https://example.com/s3cret/v1", True),
        ("https://example.com/v1?key=s3cret", True),
        ("https://example.com/v1#s3cret", True),
    ],
)
def test_only_a_plain_base_url_cannot_hide_a_key(base_url: str | None, hides: bool) -> None:
    assert ModelConfig(provider="openai-compatible", base_url=base_url).may_hide_a_key() is hides
