"""Versions of the harness's settings and rules, kept as files so that a change can be read, measured and undone.

A version is a folder in `versions/`: `harness.toml`, the `AGENTS.md` that the worker reads, and `version.toml`, which
says what changed, why, and who decided.
"""

import tomllib
from dataclasses import dataclass
from datetime import date
from difflib import unified_diff
from pathlib import Path

from harness import __version__
from harness.config import Config, Strict, load_config
from harness.repo import git, owns_repo
from harness.tools.files import Workspace

CHECKOUT = Path(__file__).parents[2]
VERSIONS = CHECKOUT / "versions"
FILES = ("version.toml", "harness.toml", "AGENTS.md")
FIRST = "v001"
"""The version that replaced nothing, so nobody had to approve it."""


class Record(Strict):
    """What `version.toml` holds."""

    changed: str
    why: str
    proposed_by: str
    approved_by: str | None = None
    """None while nobody has approved it, and for `FIRST`."""
    when: date
    based_on: str | None = None


@dataclass(frozen=True)
class Version:
    name: str
    record: Record
    config: Config
    rules: str
    """The text of its `AGENTS.md`."""


def version_names() -> list[str]:
    return sorted(folder.name for folder in VERSIONS.glob("v*"))


def version_folder(name: str) -> Path:
    if name not in (names := version_names()):
        raise ValueError(f"there is no version {name}, only: {', '.join(names) or 'none'}")
    return VERSIONS / name


def load_version(name: str) -> Version:
    folder = version_folder(name)
    record, _, rules = ((folder / file).read_text() for file in FILES)  # load_config accepts a missing harness.toml
    config = load_config(folder / "harness.toml", env={})
    return Version(name, Record.model_validate(tomllib.loads(record)), config, rules)


def diff(old: str, new: str) -> str:
    """What changed between two versions, over all their files. Empty if nothing did."""
    before, after = version_folder(old), version_folder(new)
    lines: list[str] = []
    for name in FILES:
        was, now = ((folder / name).read_text().splitlines() for folder in (before, after))
        lines += unified_diff(was, now, f"{old}/{name}", f"{new}/{name}", lineterm="")
    return "\n".join(lines)


def version_in_use(config: Config, workspace: Path) -> str:
    """The version with these settings and this workspace's `AGENTS.md`, if there is one, and the code it ran with.

    It is only a label, so a file that cannot be read never stops a run.
    """
    ws = Workspace(workspace)
    agents_md = ws.root / "AGENTS.md"
    try:
        rules = agents_md.read_text(errors="replace") if ws.contains(agents_md) and agents_md.is_file() else None
    except OSError:
        rules = None
    for name in version_names():
        try:
            version = load_version(name)
        except (OSError, ValueError):
            continue  # `harness versions` names the problem
        if (version.config, version.rules) == (config, rules):
            return f"{version.name} at {code_version()}"
    return code_version()


def code_version() -> str:
    """The commit of harness-lab. Without a repository, as in an installed package, it is the package's version."""
    if not owns_repo(CHECKOUT):
        return __version__
    head = git(CHECKOUT, "rev-parse", "--short", "HEAD")
    if head.returncode != 0:
        return "no commit"
    commit = head.stdout.strip()
    # every eval adds a file to results/, which changes nothing in the harness
    status = git(CHECKOUT, "status", "--porcelain", "--untracked-files=normal", "--", ".", ":(exclude)results")
    if status.returncode != 0:
        return f"{commit} + unknown changes"
    return f"{commit} + uncommitted changes" if status.stdout else commit
