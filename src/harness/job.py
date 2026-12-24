"""Job state that outlives a session: the feature list, progress notes and git history.

The agent never touches these files (see `PROTECTED` in tools/files.py). Only the harness marks a
feature as passed, and only after its checks pass, so a session can't talk its way to "done".
"""

import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, TypeAdapter

from harness.guides import TaskSpec

STATE_DIR = ".harness"
GIT_IDENTITY = ["-c", "user.name=harness-lab", "-c", "user.email=harness@localhost"]


class JobError(Exception):
    """A job that must not start, because that would destroy work."""


class Feature(TaskSpec):
    passes: bool = False
    attempts: int = 0


FEATURES = TypeAdapter(list[Feature])


@dataclass
class Job:
    root: Path

    @property
    def state(self) -> Path:
        return self.root / STATE_DIR

    @property
    def features_file(self) -> Path:
        return self.state / "features.json"

    @property
    def progress_file(self) -> Path:
        return self.state / "progress.md"

    def exists(self) -> bool:
        return self.features_file.is_file()

    def start(self, specs: list[TaskSpec], *, start_over: bool = False) -> None:
        if not start_over and self.exists() and self.next_open():
            raise JobError(f"{self.root} has an unfinished job; continue with --resume or replace it with --start-over")
        if has_uncommitted_work(self.root):
            raise JobError(f"{self.root} has uncommitted changes a job could discard; commit or stash them first")
        ensure_repo(self.root)
        self.state.mkdir(exist_ok=True)
        self.save([Feature(**s.model_dump()) for s in specs])
        self.progress_file.write_text("# Progress\n")

    def features(self) -> list[Feature]:
        return FEATURES.validate_json(self.features_file.read_text())

    def save(self, features: list[Feature]) -> None:
        self.features_file.write_text(FEATURES.dump_json(features, indent=2).decode() + "\n")

    def next_open(self) -> Feature | None:
        return next((f for f in self.features() if not f.passes), None)

    def update(self, feature_id: str, *, passed: bool) -> None:
        features = self.features()
        for f in features:
            if f.id == feature_id:
                f.attempts += 1
                f.passes = f.passes or passed
        self.save(features)

    def note(self, feature_id: str, status: str, text: str) -> None:
        stamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M")
        with self.progress_file.open("a") as fh:
            fh.write(f"\n## {stamp} · {feature_id} · {status}\n{text.strip() or '(no summary)'}\n")

    def recent_notes(self, count: int = 3) -> str:
        if not self.progress_file.is_file():
            return ""
        entries = self.progress_file.read_text().split("\n## ")[1:]
        return "\n\n".join(f"## {e.strip()}" for e in entries[-count:])


def git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(root), *GIT_IDENTITY, *args], capture_output=True, text=True)


def git_or_refuse(root: Path, *args: str) -> None:
    """For the starting commit: files that are not in it would be lost when a failed attempt is discarded."""
    result = git(root, *args)
    if result.returncode != 0:
        raise JobError(f"git {args[0]} failed in {root}, so the job did not start: {result.stderr.strip()[-500:]}")


def owns_repo(root: Path) -> bool:
    """True only if root is the top of its own repository, never a folder inside someone else's repo."""
    top = git(root, "rev-parse", "--show-toplevel")
    return top.returncode == 0 and Path(top.stdout.strip()).resolve() == root.resolve()


def has_uncommitted_work(root: Path) -> bool:
    """False without a commit yet: the files of such a workspace go into the starting commit."""
    if not owns_repo(root) or git(root, "rev-parse", "HEAD").returncode != 0:
        return False
    status = git(root, "status", "--porcelain", "--untracked-files=normal", "--", ".", f":(exclude){STATE_DIR}")
    return bool(status.stdout)


def ensure_repo(root: Path) -> None:
    """Version control is part of the harness: every finished feature becomes one commit.

    The workspace always gets a repository of its own. Reusing an enclosing repository would let the
    harness commit, reset and clean files that have nothing to do with the job.
    """
    if not owns_repo(root):
        git_or_refuse(root, "init", "-q")
    exclude = root / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    current = exclude.read_text() if exclude.exists() else ""
    if f"{STATE_DIR}/" not in current:
        exclude.write_text(f"{current}\n{STATE_DIR}/\n")
    if git(root, "rev-parse", "HEAD").returncode != 0:
        git_or_refuse(root, "add", "-A")
        git_or_refuse(root, "commit", "-q", "--allow-empty", "-m", "chore: starting point for the harness")


def commit(root: Path, message: str) -> bool:
    if not owns_repo(root):
        raise RuntimeError(f"refusing to commit in {root}: it is not the top of its own git repository")
    git(root, "add", "-A")
    if git(root, "diff", "--cached", "--quiet").returncode == 0:
        return False
    return git(root, "commit", "-q", "-m", message).returncode == 0


def discard_changes(root: Path) -> None:
    """Throw away a failed attempt so the next one starts clean."""
    if not owns_repo(root):
        raise RuntimeError(f"refusing to reset {root}: it is not the top of its own git repository")
    git(root, "reset", "-q", "--hard")
    git(root, "clean", "-q", "-fd")


def recent_commits(root: Path, count: int = 5) -> str:
    return git(root, "log", "--oneline", f"-{count}").stdout.strip()


class JobSummary(BaseModel):
    passed: list[str] = []
    failed: list[str] = []
    remaining: list[str] = []
    paused: str = ""
    """Why the job stopped early without failing (a provider's rate limit); resume it later."""
