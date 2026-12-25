import shutil
from pathlib import Path
from typing import Any

import pytest
from scripted import ScriptedModel, say

from harness import __version__
from harness.cli import main
from harness.config import Config, load_config
from harness.evals import Outcome
from harness.repo import JobError, commit, ensure_repo, git, last_commit
from harness.trace import read_trace
from harness.versions import all_versions, code_version, diff, load_version, version_in_use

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


def test_version_1_is_todays_configuration() -> None:
    first = load_version("v001")
    assert first.config == TODAY
    assert first.rules == (HARD / "AGENTS.md").read_text()
    assert version_in_use(TODAY, HARD) == f"v001 at {code_version()}"


def test_every_version_in_the_repository_loads_and_says_who_approved_it() -> None:
    assert all(version.record.approved_by and version.record.why for version in all_versions())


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


def test_a_version_that_waits_for_approval_is_listed_as_such(checkout: Path, capsys: pytest.CaptureFixture[str]) -> None:
    record = checkout / "versions/v002/version.toml"
    record.write_text(record.read_text().replace('approved_by = "Ada"\n', ""))
    assert main(["versions"]) == 0
    assert "v002 · 2027-01-02 · not approved · More steps." in capsys.readouterr().out


def test_the_version_in_use_has_the_same_settings_and_rules(checkout: Path) -> None:
    second = checkout / "versions/v002"
    config = load_config(second / "harness.toml", env={})
    assert version_in_use(config, second) == f"v002 at {__version__}"
    assert version_in_use(TODAY, second) == __version__  # its rules with other settings
    assert version_in_use(config, checkout / "versions/v001") == __version__
    assert version_in_use(config, checkout) == __version__  # no AGENTS.md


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
    assert first.startswith("v001 · ") and second == "v002 · 2027-01-02 · approved by Ada · More steps."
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
    monkeypatch.setattr("harness.cli.load_config", lambda: TODAY)
    monkeypatch.setattr("harness.models.chat_model", lambda *_: ScriptedModel([say("done")]))
    shutil.copy(ROOT / "harness.toml", tmp_path)
    shutil.copytree(HARD, tmp_path / "suite/workspace", ignore=shutil.ignore_patterns(".*_cache", ".venv"))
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


def stop(*_: Any, **__: Any) -> None:
    raise JobError("stopped by the test")
