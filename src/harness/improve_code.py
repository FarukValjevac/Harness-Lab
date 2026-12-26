"""Changes to the harness's own code: a coder makes one in a copy of the repository, whose own checks then run on it.

Nothing here changes the user's working tree. Of what the coder leaves behind only the allowed files count, and these
are checked in a second copy that it never touched. The evaluation runs them in a third one. A change that is kept
becomes a local branch with the description of a pull request; nothing is pushed.
"""

import hashlib
import json
import os
import shutil
import sys
import tarfile
import tempfile
import textwrap
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import Any, get_args

from harness.agent import Emit, RunResult
from harness.checks import CommandCheck
from harness.config import Config
from harness.fence import ImproveSettings, refused_paths
from harness.grading import HELD_OUT, Split
from harness.job import Job, run_job
from harness.parts.check_gate import CheckResult
from harness.parts.tools import ToolError
from harness.repo import changed_paths, ensure_repo, git, last_commit, or_refuse, owns_repo, user_identity
from harness.results import MEASURES, RULED
from harness.rounds import SESSION_ROLES, Lab, RoundError
from harness.session_process import run_apart
from harness.task import TaskSpec
from harness.tools.files import SKIP_DIRS, Workspace
from harness.tools.shell import DockerRunner, Runner
from harness.trace import redact, secret_values

PARTS = "src/harness/parts"
HARD = "practice/hard"
MEASURED = ("src", "tests", "practice", "pyproject.toml", "uv.lock", f":(exclude){HARD}/workspace/AGENTS.md")
"""What a round compares two versions with, as git finds it. The rules are saved with the round, not in its commit."""
ANSWERS = (
    *(
        f"{suite}/{folder}"
        for suite in ("practice/easy", HARD)
        for folder in ("graders", "solutions", "setups", "origins", HELD_OUT)
    ),
    f"{HARD}/tasks",
)
"""What no copy has, since code that a model wrote runs in them: it shows what a change is measured by."""
NEED_ANSWERS = (
    "tests/test_cli.py::test_a_part_that_is_off_needs_no_key",
    "tests/test_cli.py::test_eval_runs_the_easy_tasks_by_default",
    "tests/test_cli.py::test_the_tables_of_the_reviewer_and_the_screener_name_their_models",
    "tests/test_dispatch.py::test_a_task_that_raises_does_not_stop_the_others",
    "tests/test_dispatch.py::test_ctrl_c_ends_the_commands_and_records_nothing_after_it",
    "tests/test_dispatch.py::test_ctrl_c_twice_on_the_command_line_leaves_no_container",
    "tests/test_dispatch.py::test_ctrl_c_with_one_worker_stops_the_run_where_it_is",
    "tests/test_dispatch.py::test_each_run_has_its_own_models_with_the_rate_limit_of_all",
    "tests/test_dispatch.py::test_no_more_runs_at_once_than_workers",
    "tests/test_dispatch.py::test_one_worker_runs_in_the_calling_thread_and_in_order",
    "tests/test_dispatch.py::test_results_keep_the_order_of_the_runs_and_are_saved_after_each",
    "tests/test_dispatch.py::test_six_tasks_on_three_workers_are_all_recorded",
    "tests/test_dispatch.py::test_what_no_run_causes_stops_new_runs_and_keeps_those_at_work",
    "tests/test_dispatch.py::test_what_the_parts_report_reaches_the_trace_of_their_own_run",
    "tests/test_evals.py::test_a_job_is_one_run_of_all_its_features",
    "tests/test_evals.py::test_a_task_left_for_a_person_is_not_finished",
    "tests/test_evals.py::test_an_outcome_counts_every_model_call_and_its_cost",
    "tests/test_evals.py::test_eval_counts_work_the_reviewer_let_through",
    "tests/test_evals.py::test_eval_runs_grades_and_counts_crashes",
    "tests/test_evals.py::test_eval_stops_on_what_no_run_causes_and_keeps_finished_runs",
    "tests/test_evals.py::test_the_splits_of_the_hard_tasks_keep_their_rules",
    "tests/test_grading.py::test_a_linked_tests_folder_is_a_failed_grade",
    "tests/test_grading.py::test_a_workspace_without_room_for_the_hidden_test_is_a_failed_grade",
    "tests/test_grading.py::test_an_answer_passes_only_with_the_document_that_holds",
    "tests/test_grading.py::test_any_edit_of_the_easy_tasks_is_noticed",
    "tests/test_grading.py::test_every_hard_code_task_keeps_the_rule",
    "tests/test_grading.py::test_every_hard_research_task_has_a_right_answer",
    "tests/test_grading.py::test_every_hard_task_is_in_one_split_and_held_out_answers_are_apart",
    "tests/test_grading.py::test_hidden_test_replaces_a_link_at_its_path",
    "tests/test_grading.py::test_only_the_tests_that_a_hard_task_names_fail_at_its_start",
    "tests/test_grading.py::test_reference_solution_passes_and_untouched_workspace_fails",
    "tests/test_grading.py::test_research_grading",
    "tests/test_grading.py::test_the_easy_tasks_are_v1s_byte_for_byte",
    "tests/test_improve_code.py::test_the_evaluation_uses_the_changed_middleware",
    "tests/test_langfuse.py::test_a_failed_upload_does_not_stop_an_eval",
    "tests/test_langfuse.py::test_a_run_is_saved_before_it_is_sent",
    "tests/test_langfuse.py::test_an_eval_sends_a_session_for_each_run",
    "tests/test_rounds.py::test_a_whole_round_with_real_runs",
)
"""The tests that read `ANSWERS`, so they cannot run on a change. `tests/conftest.py` fails any other that does."""
NEEDS_A_VERSION = ("tests/test_versions.py::test_todays_rules_are_the_newest_versions_and_todays_settings_a_versions",)
"""Fails once a person has changed the settings or rules by hand, which a round allows."""
CHECKS = {
    "ruff": ["ruff", "check", "--output-format=concise", "."],
    "ruff format": ["ruff", "format", "--check", "."],
    "mypy": ["mypy"],
    "pytest": ["pytest", "-q", "-m", "not docker", *(f"--deselect={name}" for name in NEED_ANSWERS + NEEDS_A_VERSION)],
}
"""The repository's own checks, as in its CI but for the tests named above."""
CODER_CHANGED_NOTHING = "the coder changed nothing"
CHECK_TIMEOUT_S = 1800.0
CHECK_MEMORY = "4g"
"""For mypy, which reads LangChain too."""
NETWORK = {"http_proxy", "https_proxy", "all_proxy", "no_proxy", "ssl_cert_file", "ssl_cert_dir"}
"""Variables that a model's client may need, in either case."""
IMAGE = "harness-lab-checks"
DOCKERFILE = """\
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git procps tini \
  && rm -rf /var/lib/apt/lists/*
RUN git config --system safe.directory "*"
RUN pip install --no-cache-dir uv
WORKDIR /opt/harness-lab
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project --no-cache
ENV PATH="/opt/harness-lab/.venv/bin:$PATH" PYTHONPATH=/workspace/src
ENV PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS="-p no:cacheprovider"
WORKDIR /workspace
# Without it, the processes that the tests leave behind stay until no new one may start.
ENTRYPOINT ["tini", "--"]
"""


def refuse_without_sandbox(config: Config) -> None:
    if config.sandbox.kind != "docker":
        raise RoundError(
            'a round that changes the code needs sandbox.kind = "docker" in harness.toml, because its checks run code '
            "that nobody has approved yet"
        )


def clean_commit(lab: Lab) -> str:
    """The commit that the changes of a round start from. It has to be the code that is running."""
    if not owns_repo(lab.root):
        raise RoundError(f"{lab.root} is not a git repository, and a change to the code starts from a commit")
    if git(lab.root, "rev-parse", "--verify", "HEAD").returncode != 0:
        raise RoundError("there is no commit yet, and a change to the code starts from one")
    commit = last_commit(lab.root)
    if found := other_files(lab.root, commit):
        raise RoundError(
            f"commit or undo your changes first, because a change to the code starts from the last commit:\n{found}"
        )
    return commit


def refuse_other_code(lab: Lab, commit: str) -> None:
    """Every change is made to the commit and compared with the code that is running, so the two have to be the same."""
    if found := other_files(lab.root, commit):
        raise RoundError(
            f"the code or the tasks are not those of {commit[:12]} any more, which the round began with; "
            f"go back to them, or end the round with --stop:\n{found}"
        )


def other_files(root: Path, commit: str) -> str:
    """The files of `MEASURED` on disk that are not as in the commit, ignored ones too. Empty if there are none.

    It reads the files with a new index. `git status` would not report those that the repository's own index marks
    assume-unchanged or skip-worktree.
    """
    problem = "the code was not compared with its commit"
    with tempfile.TemporaryDirectory() as folder:
        index = Path(folder) / "index"
        or_refuse(git(root, "read-tree", "--no-sparse-checkout", commit, index=index), problem)
        changed = git(root, "diff", "--name-only", "--no-ext-diff", "-z", "--", *MEASURED, index=index)
        extra = git(root, "ls-files", "--others", "-z", "--", *MEASURED, index=index)
    names = or_refuse(changed, problem).stdout.split("\0")
    names += [path for path in or_refuse(extra, problem).stdout.split("\0") if SKIP_DIRS.isdisjoint(Path(path).parts)]
    return "\n".join(name for name in names if name)[:500]


def committed(lab: Lab, commit: str, path: str) -> str:
    """The text of a file in the commit. Empty if it is not there."""
    found = git(lab.root, "show", f"{commit}:{path}")
    return found.stdout if found.returncode == 0 else ""


def clean_copy(lab: Lab, commit: str, target: Path) -> None:
    """The files of the commit without `ANSWERS`."""
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True)
    archive = target.with_name(f"{target.name}.tar")
    made = git(lab.root, "archive", "--format=tar", f"--output={archive.resolve()}", commit)
    if made.returncode != 0:
        raise RoundError(f"the code was not copied: {made.stderr.strip()[-500:]}")
    with tarfile.open(archive) as files:
        files.extractall(target, filter="data")
    archive.unlink()

    for path in ANSWERS:
        shutil.rmtree(target / path, ignore_errors=True)
    (target / HARD / "splits.toml").write_text("".join(f"{name} = []\n" for name in get_args(Split)))


def changed_copy(lab: Lab, commit: str, files: dict[str, str], target: Path) -> None:
    clean_copy(lab, commit, target)
    for path, text in files.items():
        (target / path).write_bytes(text.encode())


def part_names(lab: Lab, commit: str) -> list[str]:
    listed = git(lab.root, "ls-tree", "-z", "--name-only", commit, f"{PARTS}/").stdout.split("\0")
    return [PurePosixPath(path).name for path in listed if path.endswith(".py")]


def part_files(lab: Lab, commit: str) -> dict[str, str]:
    return {name: committed(lab, commit, f"{PARTS}/{name}") for name in part_names(lab, commit)}


def fenced_parts(lab: Lab, commit: str, settings: ImproveSettings) -> list[str]:
    return [name for name in part_names(lab, commit) if refused_paths([f"{PARTS}/{name}"], settings, lab.root)]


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
    for path in ("results", "runs", "recipes"):  # how earlier versions did
        shutil.rmtree(copy / path, ignore_errors=True)
    spec = TaskSpec(
        id="code",
        goal=task,
        acceptance=[
            f"only Python files directly in {PARTS}/ are changed or new, and none of these: "
            + ", ".join(fenced_parts(lab, commit, settings)),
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
        raise ToolError(CODER_CHANGED_NOTHING)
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
    changed_copy(lab, commit, files, copy)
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
    """Runs commands in the copy with the packages of the commit's `uv.lock`, always in the sandbox."""
    context = copy.parent / "image"
    context.mkdir(parents=True, exist_ok=True)
    texts = {name: committed(lab, commit, name) for name in ("pyproject.toml", "uv.lock")}
    for name, text in texts.items():
        (context / name).write_text(text)
    digest = hashlib.sha256(json.dumps([DOCKERFILE, texts]).encode()).hexdigest()[:12]
    sandbox = config.sandbox.model_copy(update={"image": f"{IMAGE}:{digest}", "memory": CHECK_MEMORY})
    return DockerRunner(sandbox, DOCKERFILE, context)


def changed_session(
    lab: Lab, commit: str, files: dict[str, str], copy: Path, config: Config, workers: int
) -> Callable[..., RunResult]:
    """An agent session that runs the changed files, for an eval with so many workers. Writes the copy they run in."""
    changed_copy(lab, commit, files, copy)
    wanted = {config.model(role).key_env() for role in SESSION_ROLES} | {"HOME", "LANG", "TMPDIR", "TZ"}
    env = {name: value for name, value in os.environ.items() if name in wanted or name.lower() in NETWORK}
    env["PATH"] = os.pathsep.join([str(Path(sys.executable).parent), os.environ.get("PATH", os.defpath)])
    env |= {"PYTHONPATH": str((copy / "src").resolve()), "PYTHONDONTWRITEBYTECODE": "1"}

    def session(spec: TaskSpec, *, config: Config, **others: Any) -> RunResult:
        return run_apart(copy, env, spec, config=shared_rate(config, workers), **others)

    return session


def shared_rate(config: Config, workers: int) -> Config:
    """Each session has a rate limiter of its own in its process, where otherwise all of them share one."""
    models = {
        role: model.model_copy(update={"requests_per_minute": model.requests_per_minute / workers})
        if model.requests_per_minute
        else model
        for role, model in config.models.items()
    }
    return config.model_copy(update={"models": models})


def branch_name(version: str) -> str:
    return f"improve-{version}"


def write_pull_request(lab: Lab, round: str, commit: str, tried: dict[str, Any], verdict: dict[str, Any]) -> None:
    """A local branch with the change that was kept, and its description. After a stop, doing it again finishes it."""
    said = redact({key: value for key, value in tried.items() if key != "files"}, secret_values())
    subject = textwrap.shorten(said["changed"], 65, placeholder=" ...").rstrip(".")
    write_branch(lab.root, branch_name(said["name"]), commit, tried["files"], f"feat: {subject}\n\n{said['why']}\n")
    lab.records.mkdir(parents=True, exist_ok=True)
    lab.replace(lab.records / f"{round}.md", description(lab, round, commit, said, verdict))


def write_branch(root: Path, branch: str, commit: str, files: dict[str, str], message: str) -> None:
    """One commit on top of `commit`. The working tree, the staging area and every other branch stay as they are."""
    problem = f"the branch {branch} was not written"
    with tempfile.TemporaryDirectory() as folder:
        index, draft = Path(folder, "index"), Path(folder, "draft")
        or_refuse(git(root, "read-tree", commit, index=index), problem)
        for path, text in files.items():
            draft.write_bytes(text.encode())
            blob = or_refuse(git(root, "hash-object", "-w", "--no-filters", str(draft)), problem).stdout.strip()
            or_refuse(git(root, "update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", index=index), problem)
        tree = or_refuse(git(root, "write-tree", index=index), problem).stdout.strip()
    ref = f"refs/heads/{branch}"
    if git(root, "rev-parse", "--verify", "--quiet", ref).returncode == 0:
        if git(root, "rev-parse", f"{ref}^{{tree}}", f"{ref}^").stdout.split() != [tree, commit]:
            raise RoundError(f"the branch {branch} is there already with other content; rename it")
        return
    made = or_refuse(git(root, *user_identity(root), "commit-tree", tree, "-p", commit, "-m", message), problem)
    or_refuse(git(root, "branch", branch, made.stdout.strip()), problem)


def description(lab: Lab, round: str, commit: str, tried: dict[str, Any], verdict: dict[str, Any]) -> str:
    """The text of the pull request. How to open it is in a comment, which GitHub does not show."""
    branch, scores = branch_name(tried["name"]), []
    for name, measure in RULED.items():
        values = [verdict["held_out"][when][name] for when in ("before", "after")]
        shown = ["unknown" if value is None else MEASURES[measure].show(value) for value in values]
        scores.append(f"| {MEASURES[measure].title} | {' | '.join(shown)} |")
    diff = or_refuse(git(lab.root, "diff", "--stat", "--no-ext-diff", commit, f"refs/heads/{branch}", "--"))
    return "\n".join(
        [
            "<!-- Nothing was pushed. To open the pull request:",
            f"git push -u origin {branch}",
            f"gh pr create --head {branch} --body-file results/rounds/{round}.md -->",
            f"\n{tried['changed']}",
            f"\n## Why\n\n{tried['why']}",
            f"\n## What changed\n\n```\n{diff.stdout.rstrip()}\n```",
            "\n## Scores on the held-out tasks\n\n| | Before | After |\n| --- | --- | --- |",
            *scores,
            "\n## Verdict\n\nKept, by the rule and the limits of the repository:\n",
            *(f"- {reason}" for reason in verdict["reasons"]),
            f"\nProposed by {tried['model']}, approved by {tried['approved_by']}, measured in round {round}.\n",
        ]
    )
