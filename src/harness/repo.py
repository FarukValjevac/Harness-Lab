"""The harness's own git: the starting commit, one commit per finished feature, and discarding failed attempts.

The agent never runs git itself, and the job state in `STATE_DIR` never enters a commit.
"""

import os
import re
import subprocess
from pathlib import Path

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
RULE_FILES = (":(glob)**/.gitignore", ":(glob)**/.gitattributes", ALL_BUT_STATE[1])
"""The files that change how git treats others: which it ignores and how it writes them."""
IGNORED_FILE = f"{STATE_DIR}/ignored"
"""See `remember_ignored`."""


class JobError(Exception):
    """A job that must not start or go on, because that would destroy work."""


class NotDiscardedError(JobError):
    """A failed attempt left something behind that the next commit would take in."""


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


def or_refuse(
    done: subprocess.CompletedProcess[str], problem: str = "the job did not start"
) -> subprocess.CompletedProcess[str]:
    """For git calls that keep work safe."""
    if done.returncode != 0:
        raise JobError(f"{problem}, because git failed: {done.stderr.strip()[-500:]}")
    return done


def owns_repo(root: Path) -> bool:
    """True only if root is the top of its own repository, never a folder inside someone else's repo."""
    top = git(root, "rev-parse", "--show-toplevel")
    git_dir = git(root, "rev-parse", "--absolute-git-dir")
    root = root.resolve()
    is_top = top.returncode == 0 and Path(top.stdout.strip()).resolve() == root
    return is_top and Path(git_dir.stdout.strip()).resolve() != root  # git before 2.38 accepts root as a git folder


def uncommitted(root: Path) -> subprocess.CompletedProcess[str]:
    """One line per file: how it differs in the index, how the file differs from that, a space and its name."""
    return git(root, "status", "--porcelain", "--untracked-files=normal", KEEP_OUT_OF_NESTED, "--", *ALL_BUT_STATE)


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
    if or_refuse(uncommitted(root)).stdout:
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


def commit(root: Path, message: str) -> str:
    """The commit that holds all work but the job state: a new one, or the last one if nothing has changed since."""
    if not owns_repo(root):
        raise RuntimeError(f"refusing to commit in {root}: it is not the top of its own git repository")
    problem = "the finished work was not committed"
    added = stage(root)  # its exit code also reports the ignored job state, which it rightly leaves out
    status = or_refuse(uncommitted(root), problem).stdout.splitlines()
    if missing := [line[3:] for line in status if line[1] != " "]:  # the next failed attempt would discard them
        raise JobError(f"{problem}, because git did not add {', '.join(missing)[:200]}: {added.stderr.strip()[-500:]}")
    if git(root, "diff", "--cached", "--quiet").returncode != 0:
        or_refuse(git(root, "commit", "-q", "-m", message), problem)
    return git(root, "rev-parse", "HEAD").stdout.strip()


def remember_ignored(root: Path) -> None:
    """Record what git ignores now, so that `discard_changes` keeps it whatever an attempt does to the rules.

    Some of it may be ignored by a rule that no commit has, such as the `.gitignore` inside a virtual environment.
    """
    listed = git(root, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z")
    or_refuse(listed, "the ignored files are not known")
    (root / IGNORED_FILE).write_bytes(os.fsencode(listed.stdout))


def discard_changes(root: Path) -> None:
    """Throw away a failed attempt so the next one starts from the last commit.

    Only files that the committed rules or the user's own git settings ignore may stay, and what was ignored before
    (see `remember_ignored`).
    """
    if not owns_repo(root):
        raise RuntimeError(f"refusing to reset {root}: it is not the top of its own git repository")
    try:
        _back_to_last_commit(root)
        left = or_refuse(uncommitted(root), "git status failed").stdout.strip()
    except (JobError, OSError) as exc:
        raise NotDiscardedError(f"the changes of an attempt were not discarded: {exc}") from exc
    if left:
        raise NotDiscardedError(f"the changes of an attempt were not all discarded; git status shows:\n{left[:500]}")


def _back_to_last_commit(root: Path) -> None:
    problem = "the workspace is not as in its last commit"
    ignored = [path for path in os.fsdecode((root / IGNORED_FILE).read_bytes()).split("\0") if path]
    or_refuse(git(root, "reset", "-q", "--", *ALL_BUT_STATE), problem)
    # the committed rules first: with those of the attempt, git would leave files behind or write them differently
    _restore(root, RULE_FILES, problem)
    for path in or_refuse(git(root, "ls-files", "--others", "-z", "--", *RULE_FILES), problem).stdout.split("\0"):
        if path and not any(path == kept or (kept[-1] == "/" and path.startswith(kept)) for kept in ignored):
            (root / path).unlink()
    keep = [f"--exclude=/{re.sub(r'([\\*?[ ])', r'\\\1', path)}" for path in (f"{STATE_DIR}/", *ignored)]
    or_refuse(git(root, "clean", "-q", "-ffd", *keep), problem)  # -ff: a repository the attempt made goes too
    _restore(root, ALL_BUT_STATE, problem)


def _restore(root: Path, paths: tuple[str, ...], problem: str) -> None:
    changed = or_refuse(git(root, "diff-files", "--name-only", "-z", KEEP_OUT_OF_NESTED, "--", *paths), problem).stdout
    if changed:
        files = [f":(literal){path}" for path in changed.split("\0") if path]
        or_refuse(git(root, "restore", "-q", "--worktree", "--", *files), problem)


def workspace_diff(ws: Workspace) -> str:
    """All changes since the last commit, including new files. The harness owns git, not the agent."""
    if not owns_repo(ws.root):
        return ""
    stage(ws.root, "--intent-to-add")
    diff = git(ws.root, "diff", "HEAD", KEEP_OUT_OF_NESTED, "--").stdout
    return os.fsencode(diff).decode(errors="replace")  # a model only takes valid text


def recent_commits(root: Path, count: int = 5) -> str:
    return git(root, "log", "--oneline", f"-{count}").stdout.strip()
