"""Changes to the harness's own code: a coder makes one in a copy of the repository, whose own checks then run on it.

Nothing here changes the user's working tree. Of what the coder leaves behind only the allowed files count, and these
are checked in a second copy that it never touched.
"""

import hashlib
import json
import os
import shutil
import sys
import tarfile
from pathlib import Path, PurePosixPath
from typing import Any

from harness.agent import Emit
from harness.checks import CommandCheck
from harness.config import Config
from harness.fence import ImproveSettings, refused_paths
from harness.grading import HELD_OUT, Suite
from harness.job import Job, run_job
from harness.parts.check_gate import CheckResult
from harness.parts.tools import ToolError
from harness.repo import changed_paths, ensure_repo, git, last_commit, owns_repo
from harness.rounds import Lab, RoundError
from harness.task import TaskSpec
from harness.tools.files import Workspace
from harness.tools.shell import DockerRunner, LocalRunner, Runner

PARTS = "src/harness/parts"
CODE = ("src", "tests", "pyproject.toml", "uv.lock")
ANSWERS = (
    *(f"practice/hard/{name}" for name in ("graders", "solutions", "setups", "origins", "tasks")),
    "results",
    "runs",
    "recipes",
)
"""What the coder's copy lacks, besides all of the held-out tasks: it would show what the change is measured by."""
CHECKS = {
    "ruff": ["ruff", "check", "--output-format=concise", "."],
    "ruff format": ["ruff", "format", "--check", "."],
    "mypy": ["mypy"],
    "pytest": ["pytest", "-q", "-m", "not docker"],
}
"""The repository's own checks, as in its CI."""
CHECK_TIMEOUT_S = 1800.0
CHECK_MEMORY = "4g"
"""For mypy, which reads LangChain too."""
IMAGE = "harness-lab-checks"
DOCKERFILE = """\
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
RUN git config --system safe.directory "*"
RUN pip install --no-cache-dir uv
WORKDIR /opt/harness-lab
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project --no-cache
ENV PATH="/opt/harness-lab/.venv/bin:$PATH" PYTHONPATH=/workspace/src
ENV PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS="-p no:cacheprovider"
WORKDIR /workspace
"""


def clean_commit(lab: Lab) -> str:
    """The commit that the changes of a round start from. It has to be the code that is running."""
    if not owns_repo(lab.root):
        raise RoundError(f"{lab.root} is not a git repository, and a change to the code starts from a commit")
    if git(lab.root, "rev-parse", "--verify", "HEAD").returncode != 0:
        raise RoundError("there is no commit yet, and a change to the code starts from one")
    status = git(lab.root, "status", "--porcelain", "--untracked-files=normal", "--", *CODE)
    if status.returncode != 0 or status.stdout:
        raise RoundError(
            f"commit or undo your changes first, because a change to the code starts from the last commit:\n"
            f"{(status.stdout or status.stderr).rstrip()[:500]}"
        )
    return last_commit(lab.root)


def committed(lab: Lab, commit: str, path: str) -> str:
    """The text of a file in the commit. Empty if it is not there."""
    found = git(lab.root, "show", f"{commit}:{path}")
    return found.stdout if found.returncode == 0 else ""


def clean_copy(lab: Lab, commit: str, target: Path) -> None:
    """The files of the commit, but for the held-out tasks, which nothing that a model wrote may read."""
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True)
    archive = target.with_name(f"{target.name}.tar")
    made = git(lab.root, "archive", "--format=tar", f"--output={archive.resolve()}", commit)
    if made.returncode != 0:
        raise RoundError(f"the code was not copied: {made.stderr.strip()[-500:]}")
    with tarfile.open(archive) as files:
        files.extractall(target, filter="data")
    archive.unlink()

    suite = Suite(target / "practice/hard")
    splits = suite.splits()
    shutil.rmtree(suite.root / HELD_OUT, ignore_errors=True)
    for task in splits["held-out"]:
        for file in suite.root.glob(f"*/{task}.*"):
            file.unlink()
    texts = [f"{name} = {json.dumps([] if name == HELD_OUT else tasks)}\n" for name, tasks in splits.items()]
    (suite.root / "splits.toml").write_text("".join(texts))


def part_files(lab: Lab) -> dict[str, str]:
    return {path.name: path.read_text() for path in sorted((lab.root / PARTS).glob("*.py"))}


def fenced_parts(lab: Lab, settings: ImproveSettings) -> list[str]:
    return [name for name in part_files(lab) if refused_paths([f"{PARTS}/{name}"], settings, lab.root)]


def coder_config(config: Config, settings: ImproveSettings, left: float) -> Config:
    """The version in use for one session, within what is `left` of the round's limit."""
    h = config.harness
    limits: dict[str, Any] = {
        "parts": [*(part for part in h.parts if part != "Budget"), "Budget"],  # nobody watches it
        "checks": ["ruff"],  # the others need files that the copy lacks; all of them run afterwards
        "max_attempts": 1,
    }
    if settings.round.minutes_limit is not None:
        limits["max_minutes"] = min(h.max_minutes, left)
    else:
        limits["max_dollars"] = min(h.max_dollars or left, left)
    return config.model_copy(update={"harness": h.model_copy(update=limits)})


def change_code(
    lab: Lab,
    commit: str,
    task: str,
    copy: Path,
    config: Config,
    models: dict[str, Any],
    settings: ImproveSettings,
    runner: Runner,
    emit: Emit,
) -> dict[str, str]:
    """The files that the coder changed for the task, by path, with their new text."""
    clean_copy(lab, commit, copy)
    for path in ANSWERS:
        shutil.rmtree(copy / path, ignore_errors=True)
    spec = TaskSpec(
        id="code",
        goal=task,
        acceptance=[
            f"only Python files directly in {PARTS}/ are changed or new, and none of these: "
            + ", ".join(fenced_parts(lab, settings)),
            "`pytest -q tests/parts` passes, with the tests as they are",
            f"`ruff check .`, `ruff format --check .` and `mypy {PARTS}` pass",
        ],
    )
    job = Job(copy)
    job.start([spec])
    start = last_commit(copy)
    summary = run_job(job, config, runner=runner, emit=emit, resumable=False, **models)
    if summary.paused:
        raise RoundError(f"the coder had to stop: {summary.paused}")
    if spec.id not in summary.passed:
        raise ToolError(f"the coder did not finish: {summary.left_for_person.get(spec.id, 'no reason given')}")
    return allowed_files(copy, start, settings)


def allowed_files(copy: Path, start: str, settings: ImproveSettings) -> dict[str, str]:
    """What was changed since the commit `start`. Raises if any of it may not be."""
    changed = changed_paths(copy, start, last_commit(copy))
    if not changed:
        raise ToolError("the coder changed nothing")
    paths = sorted(changed)
    reasons = [reason for path in paths if (reason := not_a_part(copy, path))]
    if reasons := reasons + refused_paths(paths, settings, copy):
        raise ToolError("refused, and nobody was asked: " + "; ".join(reasons))
    try:
        # not `read_text`, which would hide a carriage return
        return {path: (copy / path).read_bytes().decode() for path in paths}
    except UnicodeDecodeError as exc:
        raise ToolError(f"refused, and nobody was asked: a file is not UTF-8 text ({exc.reason})") from exc


def not_a_part(copy: Path, path: str) -> str:
    """Why this changed path is refused, whatever the fence says."""
    file = copy / path
    if PurePosixPath(path).parent != PurePosixPath(PARTS) or file.suffix != ".py":
        return f"{path}: only Python files directly in {PARTS}/ may change"
    if file.is_symlink() or not file.is_file() or file.stat().st_mode & 0o111:
        return f"{path}: has to be a plain file, not deleted, a link or executable"
    return ""


def run_checks(
    lab: Lab, commit: str, files: dict[str, str], copy: Path, runner: Runner, emit: Emit
) -> tuple[list[str], CheckResult | None]:
    """The checks that the changed files pass in a clean copy, and the first one that they fail."""
    clean_copy(lab, commit, copy)
    for path, text in files.items():
        (copy / path).write_bytes(text.encode())
    ensure_repo(copy)  # some tests ask git which files there are
    passed: list[str] = []
    for name, argv in CHECKS.items():
        result = CommandCheck(name, argv, Workspace(copy), runner, timeout=CHECK_TIMEOUT_S, tail=True).run()
        emit("checks", {"results": [{"name": name, "ok": result.ok, "report": result.report}]})
        if not result.ok:
            return passed, result
        passed.append(name)
    return passed, None


def code_runner(lab: Lab, commit: str, copy: Path, config: Config) -> Runner:
    """Runs commands in the copy with the packages of the commit's `uv.lock`, and with no key in their environment."""
    if config.sandbox.kind == "local":
        return LocalRunner(local_environment(copy))
    context = copy.parent / "image"
    context.mkdir(parents=True, exist_ok=True)
    texts = {name: committed(lab, commit, name) for name in ("pyproject.toml", "uv.lock")}
    for name, text in texts.items():
        (context / name).write_text(text)
    digest = hashlib.sha256(json.dumps([DOCKERFILE, texts]).encode()).hexdigest()[:12]
    sandbox = config.sandbox.model_copy(update={"image": f"{IMAGE}:{digest}", "memory": CHECK_MEMORY})
    return DockerRunner(sandbox, DOCKERFILE, context)


def local_environment(copy: Path) -> dict[str, str]:
    """Only what programs need, and the copy's code before the installed one."""
    kept = {name: value for name, value in os.environ.items() if name in {"HOME", "LANG", "TMPDIR", "TZ"}}
    path = os.pathsep.join([str(Path(sys.executable).parent), os.environ.get("PATH", os.defpath)])
    return {**kept, "PATH": path, "PYTHONPATH": str((copy / "src").resolve())}
