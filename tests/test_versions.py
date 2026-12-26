import shutil
from pathlib import Path
from typing import Any

import pytest
from scripted import ScriptedModel, say

from harness import __version__
from harness.cli import main
from harness.config import Config, load_config
from harness.job import Job
from harness.repo import JobError, commit, ensure_repo, git, last_commit
from harness.results import Outcome
from harness.trace import read_trace
from harness.versions import code_version, diff, load_version, version_in_use, version_names

ROOT = Path(__file__).parent.parent
HARD = ROOT / "practice/hard/workspace"
TODAY = load_config(ROOT / "harness.toml", env={})


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A harness-lab without a repository, with a v002 that changes a setting and a rule of v001."""
    root = tmp_path / "harness-lab"
    first, second = root / "versions/v001", root / "versions/v002"
    shutil.copytree(ROOT / "versions/v001", first)
    shutil.copytree(first, second)
    settings, rules = second / "harness.toml", second / "AGENTS.md"
    settings.write_text(settings.read_text().replace("max_steps = 25", "max_steps = 30"))
    rules.write_text(rules.read_text() + "- Run the tests early.\n")
    (second / "version.toml").write_text(
        'changed = "More steps."\nwhy = "Runs ended early."\nproposed_by = "the improver"\napproved_by = "Ada"\n'
        'when = 2027-01-02\nbased_on = "v001"\n'
    )
    monkeypatch.setattr("harness.versions.CHECKOUT", root)
    monkeypatch.setattr("harness.versions.VERSIONS", root / "versions")
    return root


def test_todays_rules_are_the_newest_versions_and_todays_settings_a_versions() -> None:
    versions = [load_version(name) for name in version_names()]
    assert versions[-1].rules == (HARD / "AGENTS.md").read_text()
    assert TODAY in [version.config for version in versions]


def test_a_version_is_in_use_with_exactly_its_settings_and_rules(tmp_path: Path) -> None:
    for name in version_names():
        version = load_version(name)
        (tmp_path / "AGENTS.md").write_text(version.rules)
        assert version_in_use(version.config, tmp_path) == f"{name} at {code_version()}"


def test_every_version_after_the_first_says_who_approved_it() -> None:
    first, *later = [load_version(name).record for name in version_names()]
    assert first.approved_by is None and first.based_on is None
    assert all(record.approved_by and record.based_on for record in later)


def test_diff_shows_what_changed_in_every_file(checkout: Path) -> None:
    lines = diff("v001", "v002").splitlines()
    assert [line for line in lines if line.startswith("---")] == [
        "--- v001/version.toml",
        "--- v001/harness.toml",
        "--- v001/AGENTS.md",
    ]
    assert {"-max_steps = 25", "+max_steps = 30", "+- Run the tests early.", '+approved_by = "Ada"'} <= set(lines)
    assert "+max_steps = 25" in diff("v002", "v001").splitlines()
    assert diff("v001", "v001") == ""


@pytest.mark.parametrize("base", ['based_on = "v001"\n', ""])
def test_a_version_that_waits_for_approval_is_listed_as_such(
    checkout: Path, capsys: pytest.CaptureFixture[str], base: str
) -> None:
    (checkout / "versions/v002/version.toml").write_text(
        f'changed = "More steps."\nwhy = "x"\nproposed_by = "the improver"\nwhen = 2027-01-02\n{base}'
    )
    assert main(["versions"]) == 0
    assert "v002 · 2027-01-02 · not approved · More steps." in capsys.readouterr().out


@pytest.mark.parametrize(
    ("file", "text", "problem"),
    [
        ("version.toml", "changed = ", "Invalid value"),
        ("version.toml", 'changed = "x"\nwhy = "x"\nproposed_by = "x"\n', "when: Field required"),
        ("harness.toml", "[harness]\nmax_step = 1\n", "harness.max_step: Extra inputs are not permitted"),
        ("harness.toml", None, "No such file"),
        ("AGENTS.md", None, "No such file"),
    ],
)
def test_an_unreadable_version_is_named_by_the_command_and_passed_over_by_a_run(
    checkout: Path, capsys: pytest.CaptureFixture[str], file: str, text: str | None, problem: str
) -> None:
    second = checkout / "versions/v002"
    broken = shutil.copytree(second, checkout / "versions/v000") / file
    broken.unlink()
    if text:
        broken.write_text(text)
    assert version_in_use(load_config(second / "harness.toml", env={}), second) == f"v002 at {__version__}"
    assert main(["versions"]) == 2
    out, err = capsys.readouterr()
    [line] = err.splitlines()
    assert line.startswith("error: v000: ") and problem in line
    assert [listed[:4] for listed in out.splitlines()] == ["v001", "v002"]


def test_a_diff_with_a_missing_file_is_an_error_message(checkout: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (checkout / "versions/v002/AGENTS.md").unlink()
    assert main(["versions", "v001", "v002"]) == 2
    [line] = capsys.readouterr().err.splitlines()
    assert line.startswith("error: ") and "v002/AGENTS.md" in line


def test_the_version_in_use_has_the_same_settings_and_rules(checkout: Path) -> None:
    second = checkout / "versions/v002"
    config = load_config(second / "harness.toml", env={})
    assert version_in_use(config, second) == f"v002 at {__version__}"
    assert version_in_use(TODAY, second) == __version__  # its rules with other settings
    assert version_in_use(config, checkout / "versions/v001") == __version__
    assert version_in_use(config, checkout) == __version__  # no AGENTS.md


def test_a_workspace_whose_agents_md_cannot_be_read_has_no_version_name(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    second = checkout / "versions/v002"
    config = load_config(second / "harness.toml", env={})
    workspace = shutil.copytree(second, checkout / "workspace")
    read_text = Path.read_text

    def refuse(path: Path, *args: Any, **kwargs: Any) -> str:
        if path == workspace / "AGENTS.md":
            raise PermissionError("no access")  # as chmod 0 does, except for root
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", refuse)
    assert version_in_use(config, workspace) == __version__


def test_a_repository_without_a_commit_is_named_as_such(checkout: Path) -> None:
    git(checkout, "init", "-q")
    assert code_version() == "no commit"


def test_changes_that_git_cannot_tell_are_named_as_unknown(checkout: Path) -> None:
    ensure_repo(checkout)
    commit_id = code_version()
    (checkout / ".git/index").write_text("broken")
    assert code_version() == f"{commit_id} + unknown changes"


def test_a_new_file_counts_even_if_the_users_git_settings_hide_it(checkout: Path) -> None:
    ensure_repo(checkout)
    commit_id = code_version()
    git(checkout, "config", "status.showUntrackedFiles", "no")
    (checkout / "new.py").write_text("x = 1\n")
    assert code_version() == f"{commit_id} + uncommitted changes"


def test_other_settings_are_named_by_the_commit(checkout: Path) -> None:
    ensure_repo(checkout)
    head = last_commit(checkout)
    named = version_in_use(Config(), checkout)
    assert len(named) >= 7 and head.startswith(named)
    (checkout / "results").mkdir()
    (checkout / "results/new.md").write_text("an eval wrote this")
    assert version_in_use(Config(), checkout) == named
    (checkout / "new.py").write_text("x = 1\n")
    assert version_in_use(Config(), checkout) == f"{named} + uncommitted changes"
    commit(checkout, "feat: add x")
    assert version_in_use(Config(), checkout) == git(checkout, "rev-parse", "--short", "HEAD").stdout.strip() != named


def test_the_command_lists_versions_and_shows_a_diff(checkout: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["versions"]) == 0
    first, second = capsys.readouterr().out.splitlines()
    assert (
        first.startswith("v001 · 2026-12-25 · the start · ")
        and second == "v002 · 2027-01-02 · approved by Ada · More steps."
    )
    assert main(["versions", "v001", "v002"]) == 0
    assert "+max_steps = 30" in capsys.readouterr().out
    assert main(["versions", "v001", "v001"]) == 0
    assert capsys.readouterr().out == "no difference\n"


@pytest.mark.parametrize(
    ("names", "problem"),
    [
        (["v001", "v009"], "there is no version v009, only: v001, v002"),
        (["v001", "../versions/v002"], "there is no version ../versions/v002, only: v001, v002"),
        (["v001"], "name two versions to compare, or none to list them all"),
    ],
)
def test_the_command_explains_a_wrong_name(
    checkout: Path, capsys: pytest.CaptureFixture[str], names: list[str], problem: str
) -> None:
    assert main(["versions", *names]) == 2
    assert capsys.readouterr().err == f"error: {problem}\n"


@pytest.fixture
def in_lab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A folder with today's settings and the hard project, and a model that only talks."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("harness.cli.load_config", lambda: load_config(ROOT / "versions/v001/harness.toml", env={}))
    monkeypatch.setattr("harness.models.chat_model", lambda *_: ScriptedModel([say("done")]))
    shutil.copy(ROOT / "harness.toml", tmp_path)
    shutil.copytree(HARD, tmp_path / "suite/workspace", ignore=shutil.ignore_patterns(".*_cache", ".venv"))
    shutil.copyfile(ROOT / "versions/v001/AGENTS.md", tmp_path / "suite/workspace/AGENTS.md")
    (tmp_path / "suite/tasks").mkdir()
    (tmp_path / "suite/tasks/one.toml").write_text('id = "one"\ngoal = "Create the file one.py"\nacceptance = ["ok"]\n')
    return tmp_path


def test_an_eval_records_the_version_in_its_results_and_traces(in_lab: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    metas: list[dict[str, Any]] = []

    def finish(*_: Any, outcomes: list[Outcome], meta: dict[str, Any], **__: Any) -> None:
        outcomes.append(Outcome("bare", "one", "code", True, "", 1, 1))
        metas.append(meta)  # what every trace starts with, see test_evals.py

    monkeypatch.setattr("harness.cli.run_eval", finish)
    assert main(["eval", "--suite", "suite", "--configs", str(ROOT / "evals.toml"), "--only", "bare"]) == 0
    [results] = (in_lab / "results").iterdir()
    assert f"\nHarness version: v001 at {code_version()}\n" in results.read_text()
    assert [meta["harness"] for meta in metas] == [f"v001 at {code_version()}"]


def test_a_run_records_the_version_in_its_trace(in_lab: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("harness.cli.run_job", stop)
    main(["run", "suite/workspace", "--task", "suite/tasks/one.toml"])
    [trace] = in_lab.glob("runs/*/trace.jsonl")
    start = read_trace(trace)[0]
    assert start["harness"] == f"v001 at {code_version()}"
    assert start["roles"]["judge"] == {
        "provider": "ollama",
        "model": "harness-coder",
        "base_url": "http://localhost:11434/v1",
    }


def test_a_run_whose_version_cannot_be_worked_out_leaves_no_job(in_lab: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("harness.cli.version_in_use", stop)
    with pytest.raises(JobError):
        main(["run", "suite/workspace", "--task", "suite/tasks/one.toml"])
    assert not Job(in_lab / "suite/workspace").exists()


def stop(*_: Any, **__: Any) -> None:
    raise JobError("stopped by the test")
