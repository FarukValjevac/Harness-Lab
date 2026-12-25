"""The fence: what a proposal to improve the harness may never change, and the settings that `improve.toml` gives it.

Each check returns why a proposal is refused, one sentence per reason, to hand back to whoever made it. Nothing is
refused if there are none.
"""

import os
import tomllib
from collections.abc import Iterable
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Literal, Self, get_args

from pydantic import Field, field_validator, model_validator

from harness.config import Config, Role, Strict
from harness.versions import CHECKOUT

MINIMUM = (
    "improve.toml",
    "harness.toml",
    "evals.toml",
    "pyproject.toml",
    "uv.lock",
    "practice/",
    "tests/",
    ".github/",
    "src/harness/gen.py",
    "src/harness/checks.py",
    "src/harness/grading.py",
    "src/harness/parts/citations.py",
    "src/harness/parts/check_gate.py",
    "src/harness/parts/answer_gate.py",
    "src/harness/parts/tools.py",
    "src/harness/tools/",
    "src/harness/judge.py",
    "src/harness/evals.py",
    "src/harness/results.py",
    "src/harness/calibrate.py",
    "src/harness/config.py",
    "src/harness/versions.py",
    "src/harness/models.py",
    "src/harness/clients.py",
    "src/harness/cost.py",
    "src/harness/trace.py",
    "src/harness/langfuse.py",
    "src/harness/fence.py",
    "src/harness/improve.py",
    "src/harness/improver.py",
    "src/harness/rounds.py",
    "src/harness/purse.py",
    "src/harness/improve_code.py",
)
"""What the fence has to cover, whatever `improve.toml` says. The last one is a name kept for later."""
OPEN_TABLES = {"harness", "instructions"}
OPEN_MODEL_SETTINGS = {"model", "temperature", "effort", "max_tokens"}
"""What a proposal may change: these tables of `harness.toml` and, for an allowed role, these settings."""

Rate = Annotated[float, Field(ge=0, le=1, strict=True)]
Score = Annotated[float, Field(ge=0, le=3, strict=True)]
Amount = Annotated[float, Field(ge=0, allow_inf_nan=False, strict=True)]
Limit = Annotated[float, Field(gt=0, allow_inf_nan=False, strict=True)]


class Objectives(Strict):
    pass_rate: Rate
    judge_score: Score


class Margins(Strict):
    """How far each measure may move, in either direction, before it counts."""

    pass_rate: Rate
    judge_score: Score
    dollars_per_task: Amount
    minutes_per_task: Amount


class Round(Strict):
    spending_limit_usd: Limit | None = None
    minutes_limit: Limit | None = None
    workers: Annotated[int, Field(ge=1, strict=True)]
    allowed_models: list[Literal["worker", "reviewer", "screener"]]

    @model_validator(mode="after")
    def _has_one_limit(self) -> Self:
        if (self.spending_limit_usd is None) == (self.minutes_limit is None):
            raise ValueError("set spending_limit_usd or minutes_limit, and not both")
        return self


class Fence(Strict):
    paths: list[str]

    @field_validator("paths")
    @classmethod
    def _covers_the_minimum(cls, paths: list[str]) -> list[str]:
        for path in paths:
            if not is_plain(path):
                raise ValueError(not_plain(path))
            if set("*?[") & set(path):  # CODEOWNERS takes patterns, but here it would match nothing
                raise ValueError(f"{path!r} is a pattern; name the file or the whole folder instead")
        parts = [PurePosixPath(path) for path in paths]
        if missing := [path for path in MINIMUM if not any(PurePosixPath(path).is_relative_to(p) for p in parts)]:
            raise ValueError(f"has to include {', '.join(missing)}")
        return paths


class ImproveSettings(Strict):
    """What `improve.toml` holds. Nothing has a default and no environment variable changes it."""

    objectives: Objectives
    noise: Margins
    tolerance: Margins
    round: Round
    fence: Fence


def load_settings(path: Path = CHECKOUT / "improve.toml") -> ImproveSettings:
    """The user's settings. Never read them from a proposal, which could bring a fence of its own."""
    return ImproveSettings.model_validate(tomllib.loads(path.read_text()))


def refused_paths(changed: Iterable[str], settings: ImproveSettings, tree: Path) -> list[str]:
    """Why these changed paths are refused. A renamed file counts under both names.

    `tree` is the folder with the proposal's files, so that links which the proposal adds are followed too.
    """
    root = Path(os.path.realpath(tree))
    reasons = []
    for path in changed:
        if not is_plain(path):
            reasons.append(not_plain(path))
            continue
        target = Path(os.path.realpath(root / path))
        if not target.is_relative_to(root):
            reasons.append(f"{path}: leads out of the repository")
            continue
        names = (path, target.relative_to(root).as_posix())
        if fenced := next((rule for rule in settings.fence.paths if any(touches(name, rule) for name in names)), None):
            reasons.append(f"{path}: no proposal may change this, because {fenced} is in the fence")
    return reasons


def is_plain(path: str) -> bool:
    """Whether it is written as git writes it, so that it can be compared: `docs/x.md`, not `./docs/../x.md`."""
    return path.isprintable() and "\\" not in path and not {"", ".", ".."} & set(path.removesuffix("/").split("/"))


def not_plain(path: str) -> str:
    return f"{path!r} is not a plain path from the top of the repository, such as docs/HARNESS.md"


def touches(path: str, fenced: str) -> bool:
    """Whether one of them is or holds the other. Case does not count, as on a Mac."""
    changed, rule = (PurePosixPath(text.casefold()).parts for text in (path, fenced))
    shared = min(len(changed), len(rule))
    if changed[:shared] == rule[:shared]:
        return True
    # Python imports the package `judge/` or a compiled `judge.*.so` before `judge.py`
    *folder, name = rule
    return (
        name.endswith(".py")
        and list(changed[: len(folder)]) == folder
        and changed[len(folder)].split(".")[0] == name.removesuffix(".py")
    )


def refused_settings(current: Config, proposed: Config, settings: ImproveSettings) -> list[str]:
    """Why the `harness.toml` of a proposed version is refused, next to the one in use.

    Read both without environment variables: these change the worker's model.
    """
    closed = OPEN_TABLES | {"models"}
    different = differences(current.model_dump(exclude=closed), proposed.model_dump(exclude=closed))
    reasons = [f"{setting}: no proposal may change this setting" for setting in different]
    for role in get_args(Role):
        if (role in current.models) != (role in proposed.models):
            reasons.append(f"models.{role}: no proposal may add or remove this table")
            continue
        before, after = current.model(role), proposed.model(role)
        may_change = OPEN_MODEL_SETTINGS if role in settings.round.allowed_models else set()
        table, why = (
            (role, "") if role in current.models else ("worker", f", because {role} has no table and uses it too")
        )
        reasons += [
            f"models.{table}.{setting}: no proposal may change this setting{why}"
            for setting in differences(before.model_dump(exclude=may_change), after.model_dump(exclude=may_change))
        ]
        if may_change and after.model not in {before.model, *current.prices}:
            reasons.append(
                f"models.{table}.model: {after.model} has no price in harness.toml, so a proposal may not choose it"
            )
    return list(dict.fromkeys(reasons))


def differences(old: dict[str, Any], new: dict[str, Any], table: str = "") -> list[str]:
    """The names of the settings that are not the same, such as `sandbox.kind`."""
    found = []
    for name in sorted(old.keys() | new.keys()):
        before, after = old.get(name), new.get(name)
        if isinstance(before, dict) or isinstance(after, dict):
            found += differences(before or {}, after or {}, f"{table}{name}.")
        elif before != after:
            found.append(f"{table}{name}")
    return found
