"""Configuration: `harness.toml` in the working directory, overridable by environment variables."""

import os
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Provider = Literal["anthropic", "openrouter", "ollama", "openai-compatible"]
Role = Literal["worker", "reviewer", "improver", "judge", "screener"]

# Endpoints and the environment variable with the API key, per provider. Ollama runs locally and needs no key;
# hosted providers receive everything the agent sends. `openai-compatible` needs `base_url`.
PRESETS: dict[str, tuple[str, str | None]] = {
    "anthropic": ("https://api.anthropic.com/v1", "ANTHROPIC_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "ollama": ("http://localhost:11434/v1", None),
}

CONFIG_FILE = Path("harness.toml")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ModelConfig(Strict):
    provider: Provider = "ollama"
    model: str = "harness-coder"
    base_url: str | None = None
    api_key_env: str | None = None
    temperature: float = 0.2
    max_tokens: int = 1500
    """Cap on one reply. Small models sometimes never stop writing; without a cap one reply can take minutes."""
    timeout_s: float = 300.0
    requests_per_minute: float | None = None
    """Space requests out to stay under a free tier's per-minute limit. None (local models): no spacing."""
    max_wait_s: float = 120.0
    """Longest wait for a rate limit to reset. A longer one (a daily cap) pauses the job, to be resumed later."""

    def url(self) -> str:
        if self.base_url:
            return self.base_url.rstrip("/")
        if self.provider in PRESETS:
            return PRESETS[self.provider][0]
        raise ValueError("provider 'openai-compatible' needs base_url")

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
    image: str = "harness-sandbox:1"
    allow: list[str] = DEFAULT_ALLOW
    timeout_s: float = 120.0
    memory: str = "1g"
    cpus: float = 1.0


class HarnessConfig(Strict):
    """Switches for each part of the harness, so evals can measure what each one adds."""

    guides: bool = True
    checks: list[Literal["ruff", "mypy", "pytest", "imports", "citations"]] = [
        "ruff",
        "mypy",
        "pytest",
        "imports",
        "citations",
    ]
    """Checks that must pass before the agent may finish: code checks for code tasks, citations for research."""
    check_after_edit: bool = True
    """Run the fast checks (ruff, imports) after every edit and show the result right away."""
    reviewer: bool = True
    """A second agent reviews the finished work against a rubric and can send it back."""
    review_rounds: int = 2
    """How often the reviewer may reject before the work is accepted anyway (and marked as such)."""
    memory: bool = True
    """Give each session the progress notes and recent commits of earlier sessions."""
    max_steps: int = 40
    max_minutes: float = 15.0
    max_dollars: Annotated[float, Field(gt=0, allow_inf_nan=False)] | None = None
    """Limit per feature, over all its sessions and every model's calls. None: no limit."""
    context_reset: bool = True
    """Start a fresh session with a handoff note before the context window overflows."""
    context_tokens: int = 8192
    """The model's context window. Must match OLLAMA_CONTEXT_LENGTH; Ollama alone defaults to 4096 (see README)."""
    reset_at: float = 0.75
    max_resets: int = 3


class Config(Strict):
    models: dict[Role, ModelConfig] = {"worker": ModelConfig()}
    """One model per role. A role left out uses the worker's model."""
    prices: dict[str, Price] = {}
    """Per model id, for providers that do not report what a call cost."""
    sandbox: SandboxConfig = SandboxConfig()
    harness: HarnessConfig = HarnessConfig()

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
    data: dict[str, Any] = tomllib.loads(path.read_text()) if path.exists() else {}
    models: dict[str, Any] = dict(data.get("models") or {})
    worker = {**models.get("worker", {}), **{field: env[var] for var, field in ENV_OVERRIDES.items() if env.get(var)}}
    return Config.model_validate({**data, "models": {**models, "worker": worker}})
