"""The harness's own git: the starting commit, one commit per finished feature, and discarding failed attempts.

The agent never runs git itself, and the job state in `STATE_DIR` never enters a commit.
"""

import os
import shutil
import subprocess
import threading
from pathlib import Path

from harness.tools.files import Workspace

STATE_DIR = ".harness"
ALL_BUT_STATE = (".", f":(exclude,literal){STATE_DIR}")
GIT_IDENTITY = ["-c", "user.name=harness-lab", "-c", "user.email=harness@localhost"]
GIT_SAFETY = [
    *("-c", "core.hooksPath=/dev/null"),
    *("-c", "core.fsmonitor=false"),
    *("-c", "commit.gpgsign=false"),
    *("-c", "submodule.recurse=false"),
    *("-c", "diff.submodule=short"),
    *("-c", "safe.bareRepository=explicit"),
]
"""The harness's own git runs no hooks, file monitor or signing program, stays out of repositories nested in the
workspace and only uses a repository in a `.git` folder."""
KEEP_OUT_OF_NESTED = "--ignore-submodules=dirty"
"""For `status` and `diff`: report a nested repository's commit without looking inside it."""
RULE_FILES = (":(glob)**/.gitignore", ":(glob)**/.gitattributes", ALL_BUT_STATE[1])
"""The files that change how git treats others: which it ignores and how it writes them."""
RULES_DIR = f"{STATE_DIR}/rules"
"""See `keep_rules`."""
NOT_COMMITTED = "the finished work was not committed"


class JobError(Exception):
    """A job that must not start or go on, because that would destroy work."""


class NotDiscardedError(JobError):
    """A failed attempt left something behind that the next commit would take in."""


def git(root: Path, *args: str, index: Path | None = None) -> subprocess.CompletedProcess[str]:
    """The only way the harness runs git on the host. `index` replaces the repository's own staging area."""
    command = ["git", "-C", str(root), *GIT_IDENTITY, *GIT_SAFETY, *args]
    # a terminal sends Ctrl-C to its whole process group: in a worker thread, which does not hear of it, a git command
    # that it ends would look like a failure of the run
    group = None if threading.current_thread() is threading.main_thread() else 0
    env = {**os.environ, "GIT_INDEX_FILE": str(index)} if index else None
    done = subprocess.run(command, capture_output=True, process_group=group, env=env)
    # not text=True: file names may hold any byte, and a carriage return must stay one
    return subprocess.CompletedProcess(command, done.returncode, os.fsdecode(done.stdout), os.fsdecode(done.stderr))


def user_identity(root: Path) -> list[str]:
    """Git options for a commit in the user's name. None if git does not know it: then the harness's own name stays."""
    options = []
    for key in ("user.name", "user.email"):
        values = git(root, "config", "--get-all", key).stdout.splitlines()[:-1]  # the last one is in `GIT_IDENTITY`
        if not values:
            return []
        options += ["-c", f"{key}={values[-1]}"]
    return options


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


def stage_all(root: Path, problem: str) -> None:
    """Stage all work or refuse: the next failed attempt would discard a file that no commit has."""
    added = stage(root)  # its exit code also reports the ignored job state, which it rightly leaves out
    status = or_refuse(uncommitted(root), problem).stdout.splitlines()
    if missing := [line[3:] for line in status if line[1] != " "]:
        raise JobError(f"{problem}, because git did not add {', '.join(missing)[:200]}: {added.stderr.strip()[-500:]}")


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
        stage_all(root, "the job did not start")
        or_refuse(git(root, "commit", "-q", "--allow-empty", "-m", "chore: starting point for the harness"))


def _stage_work(root: Path) -> None:
    """Stage all work, or raise: the next failed attempt would discard what is missing from the commit."""
    if not owns_repo(root):
        raise RuntimeError(f"refusing to commit in {root}: it is not the top of its own git repository")
    stage_all(root, NOT_COMMITTED)


def commit(root: Path, message: str) -> str:
    """The commit that holds all work but the job state: a new one, or the last one if nothing has changed since."""
    _stage_work(root)
    if git(root, "diff", "--cached", "--quiet").returncode != 0:
        or_refuse(git(root, "commit", "-q", "-m", message), NOT_COMMITTED)
    return last_commit(root)


def work_tree(root: Path) -> str:
    """The git tree the next commit would hold. Stages the work, as `commit` does; git may delete the tree in time."""
    _stage_work(root)
    return or_refuse(git(root, "write-tree"), NOT_COMMITTED).stdout.strip()


def changed_paths(root: Path, old: str, new: str) -> set[str] | None:
    """What differs between two commits or trees, a renamed file under both names. None: git does not have both."""
    options = ("-r", "--no-renames", "--name-only", "-z", KEEP_OUT_OF_NESTED)
    listed = git(root, "diff-tree", *options, "--end-of-options", old, new, "--", *ALL_BUT_STATE)
    return set(listed.stdout.split("\0")) - {""} if listed.returncode == 0 else None


def last_commit(root: Path) -> str:
    return git(root, "rev-parse", "HEAD").stdout.strip()


def _uncommitted_rules(root: Path, problem: str) -> dict[str, bytes | None]:
    """The rule files that no commit has, ignored ones too, and what they say. None for a link: git follows none."""
    listed = or_refuse(git(root, "ls-files", "--others", "-z", "--", *RULE_FILES), problem).stdout.split("\0")
    return {path: None if (root / path).is_symlink() else (root / path).read_bytes() for path in listed if path}


def keep_rules(root: Path) -> None:
    """Copy the rule files that no commit has, so that `discard_changes` can put them back.

    Such a file may hide what a person needs, like the `.gitignore` inside a virtual environment.
    """
    problem = "the uncommitted ignore rules were not kept"
    kept, new, old = (root / f"{RULES_DIR}{suffix}" for suffix in ("", ".new", ".old"))
    try:
        for leftover in (new, old):
            shutil.rmtree(leftover, ignore_errors=True)
        new.mkdir()
        for path, rules in _uncommitted_rules(root, problem).items():
            if rules is not None:
                (new / path).parent.mkdir(parents=True, exist_ok=True)
                (new / path).write_bytes(rules)
        # never only some of the rules, or a failed attempt would cost a person's files; if there are none, `run_job`
        # keeps them again
        if kept.exists():
            kept.replace(old)
        new.replace(kept)
        shutil.rmtree(old, ignore_errors=True)
    except OSError as exc:
        raise JobError(f"{problem}: {exc}") from exc


def discard_changes(root: Path) -> None:
    """Throw away a failed attempt so the next one starts from the last commit.

    Only files that the committed rules, the user's own git settings or the kept rules (see `keep_rules`) ignore stay.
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
    or_refuse(git(root, "reset", "-q", "--", *ALL_BUT_STATE), problem)
    # the rules first: with those of the attempt, git would leave files behind or write them differently
    _restore(root, RULE_FILES, problem)
    _put_back_rules(root, problem)
    # git does not look into a repository inside this one, and `clean` would delete all of it, ignored files included
    while new := _new_repositories(root, problem):
        for repo in new:
            git_dir = root / repo / ".git"
            shutil.rmtree(git_dir) if git_dir.is_dir() and not git_dir.is_symlink() else git_dir.unlink()
        _put_back_rules(root, problem)  # git sees the rules in there only now
    or_refuse(git(root, "clean", "-q", "-fd", f"--exclude=/{STATE_DIR}/"), problem)
    _restore(root, ALL_BUT_STATE, problem)


def _new_repositories(root: Path, problem: str) -> list[str]:
    """The folders that an attempt made a git repository. One from before the job is ignored, or no job starts."""
    listed = git(root, "ls-files", "--others", "--exclude-standard", "-z", "--", *ALL_BUT_STATE)
    return [path for path in or_refuse(listed, problem).stdout.split("\0") if path.endswith("/")]


def _put_back_rules(root: Path, problem: str) -> None:
    """Of the rule files that no commit has, leave exactly the kept ones."""
    copies = root / RULES_DIR
    if not copies.is_dir():
        raise JobError(f"{problem}: {RULES_DIR}, which says what to keep, is missing")
    kept = {str(copy.relative_to(copies)): copy.read_bytes() for copy in copies.rglob("*") if copy.is_file()}
    for path, rules in _uncommitted_rules(root, problem).items():
        if rules != kept.get(path):
            (root / path).unlink()
    for path, rules in kept.items():
        file = root / path
        in_real_folder = file.parent.is_dir() and file.parent.resolve() == root.resolve() / Path(path).parent
        if in_real_folder and not file.is_file():
            with file.open("xb") as new:  # fails if anything is in the way: without its rule, `clean` deletes the rest
                new.write(rules)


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
