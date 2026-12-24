"""Job state that outlives a session: the feature list, progress notes and git history.

The agent never touches these files (see `PROTECTED` in tools/files.py). Only the harness marks a
feature as passed, and only after its checks pass, so a session can't talk its way to "done".
"""

import os
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, TypeAdapter

from harness.task import TaskSpec
from harness.tools.files import Workspace

STATE_DIR = ".harness"
ALL_BUT_STATE = (".", f":(exclude,literal){STATE_DIR}")
GIT_IDENTITY = ["-c", "user.name=harness-lab", "-c", "user.email=harness@localhost"]
GIT_SAFETY = [
    *("-c", "core.hooksPath=/dev/null"),
    *("-c", "core.fsmonitor=false"),
    *("-c", "submodule.recurse=false"),
    *("-c", "diff.submodule=short"),
    *("-c", "safe.bareRepository=explicit"),
]
"""The harness's own git runs no hooks or file monitor, stays out of repositories nested in the workspace and only
uses a repository in a `.git` folder."""
KEEP_OUT_OF_NESTED = "--ignore-submodules=dirty"
"""For `status` and `diff`: report a nested repository's commit without looking inside it."""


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
        refuse_uncommitted_work(self.root)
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
    """The only way the harness runs git on the host."""
    command = ["git", "-C", str(root), *GIT_IDENTITY, *GIT_SAFETY, *args]
    done = subprocess.run(command, capture_output=True)
    # not text=True: file names may hold any byte, and a carriage return must stay one
    return subprocess.CompletedProcess(command, done.returncode, os.fsdecode(done.stdout), os.fsdecode(done.stderr))


def stage(root: Path, *options: str) -> subprocess.CompletedProcess[str]:
    """Stage all but the job state. Of a nested repository only its commit: `git add` would enter it.

    Returns the result of `git add`, which fails when it could not stage every file.
    """
    entries = git(root, "ls-files", "--stage", "-z").stdout.split("\0")
    nested = [entry.split("\t", 1)[1] for entry in entries if entry.startswith("160000 ")]
    added = git(root, "add", *options, "--", ".", *(f":(exclude,literal){path}" for path in (STATE_DIR, *nested)))
    git(root, "update-index", "--add", "--remove", "--", *nested)
    return added


def or_refuse(done: subprocess.CompletedProcess[str]) -> subprocess.CompletedProcess[str]:
    """For git calls that a safe start depends on."""
    if done.returncode != 0:
        raise JobError(f"the job did not start, because git failed: {done.stderr.strip()[-500:]}")
    return done


def owns_repo(root: Path) -> bool:
    """True only if root is the top of its own repository, never a folder inside someone else's repo."""
    top = git(root, "rev-parse", "--show-toplevel")
    git_dir = git(root, "rev-parse", "--absolute-git-dir")
    root = root.resolve()
    is_top = top.returncode == 0 and Path(top.stdout.strip()).resolve() == root
    return is_top and Path(git_dir.stdout.strip()).resolve() != root  # git before 2.38 accepts root as a git folder


def refuse_uncommitted_work(root: Path) -> None:
    """Without a commit yet, only edits git is told to skip count: the rest goes into the starting commit."""
    if not owns_repo(root):
        return
    tracked = or_refuse(git(root, "ls-files", "-v", "-z")).stdout.split("\0")
    skipped = [entry[2:] for entry in tracked if entry[:1].islower()]  # lowercase: marked assume-unchanged
    if skipped:
        raise JobError(
            f"git does not report edits to {skipped[0]} in {root}, so a job could discard them; "
            "run git update-index --no-assume-unchanged on it first"
        )
    if git(root, "rev-parse", "--verify", "HEAD").returncode != 0:
        return
    status = git(root, "status", "--porcelain", "--untracked-files=normal", KEEP_OUT_OF_NESTED, "--", *ALL_BUT_STATE)
    if or_refuse(status).stdout:
        raise JobError(f"{root} has uncommitted changes a job could discard; commit or stash them (git stash -u) first")


def ensure_repo(root: Path) -> None:
    """Version control is part of the harness: every finished feature becomes one commit.

    The workspace always gets a repository of its own. Reusing an enclosing repository would let the
    harness commit, reset and clean files that have nothing to do with the job.
    """
    if not owns_repo(root):
        or_refuse(git(root, "init", "-q"))
    exclude = root / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    current = exclude.read_text() if exclude.exists() else ""
    if f"{STATE_DIR}/" not in current:
        exclude.write_text(f"{current}\n{STATE_DIR}/\n")
    if git(root, "rev-parse", "--verify", "HEAD").returncode != 0:
        or_refuse(stage(root))  # a file missing from this commit would be lost with the first failed attempt
        or_refuse(git(root, "commit", "-q", "--allow-empty", "-m", "chore: starting point for the harness"))


def commit(root: Path, message: str) -> bool:
    if not owns_repo(root):
        raise RuntimeError(f"refusing to commit in {root}: it is not the top of its own git repository")
    stage(root)
    if git(root, "diff", "--cached", "--quiet").returncode == 0:
        return False
    return git(root, "commit", "-q", "-m", message).returncode == 0


def discard_changes(root: Path) -> None:
    """Throw away a failed attempt so the next one starts clean."""
    if not owns_repo(root):
        raise RuntimeError(f"refusing to reset {root}: it is not the top of its own git repository")
    git(root, "restore", "-q", "--source=HEAD", "--staged", "--worktree", "--", *ALL_BUT_STATE)
    git(root, "clean", "-q", "-fd", "-e", f"/{STATE_DIR}/")


def workspace_diff(ws: Workspace) -> str:
    """All changes since the last commit, including new files. The harness owns git, not the agent."""
    if not owns_repo(ws.root):
        return ""
    stage(ws.root, "--intent-to-add")
    diff = git(ws.root, "diff", "HEAD", KEEP_OUT_OF_NESTED, "--").stdout
    return os.fsencode(diff).decode(errors="replace")  # a model only takes valid text


def recent_commits(root: Path, count: int = 5) -> str:
    return git(root, "log", "--oneline", f"-{count}").stdout.strip()


class JobSummary(BaseModel):
    passed: list[str] = []
    failed: list[str] = []
    remaining: list[str] = []
    paused: str = ""
    """Why the job stopped early without failing (a provider's rate limit); resume it later."""
