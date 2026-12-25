"""Configuration: `harness.toml` in the working directory, overridable by environment variables."""

import os
import re
import tomllib
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Annotated, Any, Literal, Self, get_args
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from harness.parts.reviewer import RUBRICS
from harness.task import ROLES

Provider = Literal["anthropic", "openrouter", "ollama", "openai-compatible"]
Role = Literal["worker", "reviewer", "improver", "judge", "screener"]
Part = Literal[
    "Guides",
    "CheckGate",
    "CitationGuard",
    "Reviewer",
    "Screener",
    "ContextReset",
    "Budget",
    "LoopBreaker",
    "TrimHistory",
    "ToolErrors",
    "ToolRepair",
]
"""The middleware in `harness.parts` that a session can use, by class name."""
DEFAULT_PARTS: list[Part] = [part for part in get_args(Part) if part != "Screener"]
"""All but the one that costs a model call per tool result, which small local models cannot afford."""

# Endpoints and the environment variable with the API key, per provider. Ollama runs locally and needs no key;
# hosted providers receive everything the agent sends. `openai-compatible` needs `base_url`.
PRESETS: dict[str, tuple[str, str | None]] = {
    "anthropic": ("https://api.anthropic.com/v1", "ANTHROPIC_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "ollama": ("http://localhost:11434/v1", None),
}

CONFIG_FILE = Path("harness.toml")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)  # a URL in it can hold a password


def is_clear_url(text: str) -> bool:
    try:
        url = urlsplit(text)
        _ = url.port  # raises ValueError if it is not a port
    except ValueError:
        return False
    return url.scheme in ("http", "https") and bool(url.hostname) and "@" not in url.path + url.query + url.fragment


PLAIN_URL = re.compile(r"https?://[^/?#@\s]+(/(api|openai|inference|v\d{1,2}))*/?")


class ModelConfig(Strict):
    provider: Provider = "ollama"
    model: str = "harness-coder"
    base_url: str | None = None
    api_key_env: str | None = None
    temperature: float = 0.2
    """Not sent to Anthropic, whose API refuses it."""
    effort: Literal["low", "medium", "high", "xhigh", "max"] | None = None
    """How much a Claude model thinks. None: the model's own default."""
    max_tokens: int = 1500
    """Cap on one reply. Small models sometimes never stop writing; without a cap one reply can take minutes.

    A Claude model's thinking counts too, so it needs far more (see docs/MODELS.md).
    """
    timeout_s: float = 300.0
    requests_per_minute: float | None = None
    """Space requests out to stay under a free tier's per-minute limit. None (local models): no spacing."""
    max_wait_s: float = 120.0
    """Longest wait for a rate limit to reset. A longer one (a daily cap) pauses the job, to be resumed later."""

    @field_validator("base_url")
    @classmethod
    def _base_url_is_clear(cls, base_url: str | None) -> str | None:
        """Refuse a URL in which `endpoint` could take a password for another part. The message never quotes it."""
        if base_url and not is_clear_url(base_url):
            raise ValueError(
                'must be a full http:// or https:// URL with a valid host and port, and without "@" after the host; '
                "in a user name or password, write / ? # and @ as %2F %3F %23 and %40"
            )
        return base_url

    @model_validator(mode="after")
    def _effort_is_for_claude(self) -> Self:
        if self.effort and self.provider != "anthropic":
            raise ValueError('effort works only with provider "anthropic"')
        return self

    def url(self) -> str:
        if self.base_url:
            return self.base_url.rstrip("/")
        if self.provider in PRESETS:
            return PRESETS[self.provider][0]
        raise ValueError("provider 'openai-compatible' needs base_url")

    def endpoint(self) -> str:
        """The address for traces, results and messages.

        Of a `base_url` only the scheme, host and port: every other part, the path too, can hold a password or a key.
        Empty if `base_url` is missing, which matters only once the role is used.
        """
        if self.base_url:
            url = urlsplit(self.base_url)
            return f"{url.scheme}://{url.netloc.rpartition('@')[2]}"
        return PRESETS.get(self.provider, ("", None))[0]

    def may_hide_a_key(self) -> bool:
        """Whether `base_url` has more than a scheme, host, port and a usual path such as `/v1` or `/api/v1`."""
        return bool(self.base_url) and not PLAIN_URL.fullmatch(self.base_url or "")

    def key_env(self) -> str | None:
        """The environment variable that holds this model's API key, if it needs one."""
        return self.api_key_env or PRESETS.get(self.provider, ("", None))[1]

    def api_key(self, env: Mapping[str, str] = os.environ) -> str | None:
        name = self.key_env()
        return env.get(name) if name else None


Dollars = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class Price(Strict):
    """What a hosted model costs, in dollars per million tokens."""

    input: Dollars
    output: Dollars
    cache_read: Dollars | None = None
    cache_write: Dollars | None = None
    """Input tokens read from and written to the provider's prompt cache. None: they cost the same as `input`."""


DEFAULT_ALLOW = [
    "python",
    "pytest",
    "ruff",
    "mypy",
    "ls",
    "cat",
    "head",
    "tail",
    "wc",
    "grep",
    "find",
    "diff",
    "echo",
]


class SandboxConfig(Strict):
    kind: Literal["docker", "local"] = "docker"
    # "local" runs commands directly on this machine without isolation: only for trusted models.
    image: str = "harness-sandbox:2"
    allow: list[str] = DEFAULT_ALLOW
    timeout_s: float = 120.0
    memory: str = "1g"
    cpus: float = 1.0


REPLACED: dict[str, Part] = {"guides": "Guides", "reviewer": "Reviewer", "context_reset": "ContextReset"}
"""The on/off settings of v1, and the part that each one switched."""


def v1_settings(table: Mapping[str, Any]) -> tuple[list[str], list[Part], list[str]]:
    """What a `[harness]` table or an eval's entry still has from v1: its settings, the parts that they switched off,
    and the `checks` line to write instead, if any."""
    old = [f"`{name}`" for name in REPLACED if name in table]
    off = [part for name, part in REPLACED.items() if table.get(name) is False]
    checks, line = table.get("checks"), []
    names_parts = "parts" in table or "drop" in table  # then the file is new, and `checks` says nothing of citations
    if checks == [] and names_parts:
        old.append('`checks = []` (no "CheckGate")')
        off.append("CheckGate")
    elif checks == []:
        old.append('`checks = []` (no "CheckGate" for code, no "CitationGuard" for research)')
        off += ["CheckGate", "CitationGuard"]
    elif isinstance(checks, list):
        if "citations" in checks:
            old.append("`checks`")
            if rest := [check for check in checks if check != "citations"]:
                line = [toml_list("checks", rest)]
            else:
                off.append("CheckGate")
        elif old and not names_parts:  # next to v1's switches, a list without "citations" left them unchecked
            off.append("CitationGuard")
    return old, off, line


def toml_list(name: str, values: Iterable[object]) -> str:
    return f"{name} = [{', '.join(f'"{value}"' for value in values)}]"


class HarnessConfig(Strict):
    """The parts of the harness and their settings. The evals leave parts out to measure what each one adds."""

    parts: list[Part] = DEFAULT_PARTS
    """The parts to use, in any order: the code runs them in the one that works."""
    checks: list[Literal["ruff", "mypy", "pytest", "imports"]] = ["ruff", "mypy", "pytest", "imports"]
    """What `CheckGate` runs: the checks that must pass before the agent may finish a code task.

    Never empty: a session without checks is one without `CheckGate`.
    """
    check_after_edit: bool = True
    """Run the fast checks (ruff, imports) after every edit and show the result right away."""
    review_rounds: int = 2
    """How often the reviewer may reject before the work is accepted anyway (and marked as such)."""
    memory: bool = True
    """Give each session the progress notes and recent commits of earlier sessions."""
    max_attempts: Annotated[int, Field(ge=1)] = 2
    """How often a feature may fail before it is left for a person. Every attempt starts from the last commit.

    Files that the committed `.gitignore` ignores stay from one attempt to the next.
    """
    max_steps: int = 40
    max_minutes: float = 15.0
    max_dollars: Annotated[float, Field(gt=0, allow_inf_nan=False)] | None = None
    """Limit per feature, over all its attempts and sessions and every model's calls. None: no limit."""
    context_tokens: int = 8192
    """The model's context window. Must match OLLAMA_CONTEXT_LENGTH; Ollama alone defaults to 4096 (see README)."""
    reset_at: float = 0.75
    max_resets: int = 3

    @model_validator(mode="before")
    @classmethod
    def _no_v1_settings(cls, data: Any) -> Any:
        old, off, line = v1_settings(data) if isinstance(data, dict) else ([], [], [])
        if not old:
            return data
        listed = data.get("parts")
        parts = [part for part in (listed if isinstance(listed, list) else DEFAULT_PARTS) if part not in off]
        what = f"replace {', '.join(old)} with the following (a part that is not in the list is off)"
        raise ValueError("\n".join([what, toml_list("parts", parts), *line]))

    @model_validator(mode="after")
    def _dollar_limit_is_kept(self) -> Self:
        if self.max_dollars is not None and "Budget" not in self.parts:
            raise ValueError('max_dollars needs "Budget" in `parts`, which keeps the limit')
        return self


Text = Annotated[str, Field(pattern=r"\S")]
"""Not empty, and more than white space."""
Rubric = Annotated[list[Text], Field(min_length=1)]


class Instructions(Strict):
    """What the worker is told and what the reviewer judges by, for code and for research tasks."""

    worker_code: Text = ROLES["code"]
    worker_research: Text = ROLES["research"]
    reviewer_code: Rubric = RUBRICS["code"]
    reviewer_research: Rubric = RUBRICS["research"]


class Config(Strict):
    models: dict[Role, ModelConfig] = {"worker": ModelConfig()}
    """One model per role. A role left out uses the worker's model."""
    prices: dict[str, Price] = {}
    """Per model id, for providers that do not report what a call cost."""
    sandbox: SandboxConfig = SandboxConfig()
    harness: HarnessConfig = HarnessConfig()
    instructions: Instructions = Instructions()

    def model(self, role: Role = "worker") -> ModelConfig:
        return self.models.get(role) or self.models.get("worker") or ModelConfig()


ENV_OVERRIDES = {
    "HARNESS_PROVIDER": "provider",
    "HARNESS_MODEL": "model",
    "HARNESS_BASE_URL": "base_url",
}


def load_config(path: Path | None = None, env: Mapping[str, str] = os.environ) -> Config:
    """Read `harness.toml` (if present), then apply the `HARNESS_*` environment overrides to the worker."""
    path = path or CONFIG_FILE
    return parse_config(path.read_text() if path.exists() else "", env)


def parse_config(text: str, env: Mapping[str, str]) -> Config:
    data: dict[str, Any] = tomllib.loads(text)
    models = _table(data, "models", "models")
    worker = _table(models, "worker", "models.worker")
    changed = {field: env[var] for var, field in ENV_OVERRIDES.items() if env.get(var)}
    return Config.model_validate({**data, "models": {**models, "worker": {**worker, **changed}}})


def _table(data: Mapping[str, Any], key: str, name: str) -> dict[str, Any]:
    if not isinstance(table := data.get(key, {}), dict):
        raise ValueError(f"{name}: has to be a table")
    return table
