import tomllib
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from scripted import ScriptedModel, call, say

from harness import cli
from harness.gen import KINDS, Edit, NoCandidateError, brief, generate, toml_edits, toml_string
from harness.grading import Suite, broken_rule
from harness.task import load_task
from harness.tools.shell import LocalRunner

HARD = Path(__file__).parent.parent / "practice/hard/workspace"


@pytest.fixture(scope="session")
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A project like the hard one, but so small that its checks take no time."""
    root = tmp_path_factory.mktemp("project")
    contents = {
        "pyproject.toml": (HARD / "pyproject.toml").read_text(),
        "harness-rules.toml": '[[imports]]\nmodule = "lumen.units"\nmust_not_import = ["lumen.clock"]\n',
        "docs/rules-1-time.md": "# Time\n",
        "docs/rules-2-members.md": "# Members\n",
        "src/lumen/__init__.py": "",
        "src/lumen/units.py": "type WattHours = int\n",
        "src/lumen/clock.py": "type Month = int\n",
        "tests/__init__.py": "",
    }
    for name, text in contents.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return root


GOOD: dict[str, Any] = {
    "id": "whole-kwh",
    "goal": "Add whole_kwh(energy) to lumen.units, which rounds an energy down to whole kilowatt-hours",
    "acceptance": ["whole_kwh(energy: WattHours) -> int is in lumen.units", 'its docstring says "rounded down"'],
    "grader": "from lumen.units import whole_kwh\n\n\ndef test_hidden() -> None:\n    assert whole_kwh(1999) == 1\n",
    "solution": [
        {
            "file": "src/lumen/units.py",
            "new": '\n\ndef whole_kwh(energy: WattHours) -> int:\n    """Rounded down."""\n    return energy // 1000\n',
        },
        {
            "file": "tests/test_whole_kwh.py",
            "new": "from lumen.units import whole_kwh\n\n\ndef test_it() -> None:\n    assert whole_kwh(1000) == 1\n",
        },
    ],
    "setup": [{"file": "docs/notes.md", "new": "# Notes\n"}],
}


def write(**changes: Any) -> AIMessage:
    return call("Draft", **(GOOD | changes))


def files(root: Path) -> dict[str, str]:
    return {str(path.relative_to(root)): path.read_text() for path in root.rglob("*") if path.is_file()}


def test_the_same_seed_and_replies_write_the_same_files(project: Path, tmp_path: Path) -> None:
    models = [ScriptedModel([write()]) for _ in range(2)]
    for n, model in enumerate(models):
        generate("conventions", 7, model, Suite(tmp_path / str(n), project), LocalRunner())
    assert files(tmp_path / "0") == files(tmp_path / "1")
    assert files(tmp_path / "0").keys() == {
        f"{folder}/whole-kwh.{end}"
        for folder, end in [
            ("tasks", "toml"),
            ("graders", "py"),
            ("solutions", "toml"),
            ("setups", "toml"),
            ("origins", "toml"),
        ]
    }
    assert models[0].calls == models[1].calls
    origin = tomllib.loads((tmp_path / "0/origins/whole-kwh.toml").read_text())
    assert origin == {"kind": "conventions", "made": "generated with fake, seed 7"}


def test_a_written_candidate_keeps_the_rule_for_every_task(project: Path, tmp_path: Path) -> None:
    suite = Suite(tmp_path / "out", project)
    task = generate("conventions", 1, ScriptedModel([write()]), suite, LocalRunner()).task
    assert load_task(tmp_path / "out/tasks/whole-kwh.toml") == task
    assert broken_rule(suite, task, LocalRunner(), tmp_path / "check") == ""


NO_TEST = "def test_hidden() -> None:\n    pass\n"
UNTYPED = "\n\ndef whole_kwh(energy):\n    return energy // 1000\n"
FORBIDDEN = "\nfrom lumen.clock import Month  # noqa\n"


@pytest.mark.parametrize(
    ("reply", "told"),
    [
        (write(grader=NO_TEST), "pass without the solution"),
        (write(solution=[]), "the reply was not a task"),
        (write(solution=GOOD["solution"][1:]), "the reference solution fails the hidden tests"),
        (write(solution=[{"file": "src/lumen/units.py", "new": UNTYPED}]), "the reference solution fails mypy"),
        (write(solution=[*GOOD["solution"], {"file": "src/lumen/units.py", "new": FORBIDDEN}]), "must not import"),
        (write(solution=[{"file": "../outside.py", "new": "x = 1\n"}]), "outside the workspace"),
        (write(setup=[{"file": "docs/notes.md", "old": "a", "new": "b"}]), "docs/notes.md"),
        (write(id="../up"), "id"),
        (write(acceptance="not a list"), "the reply was not a task"),
        (say("I would rather not."), "the reply was not a task"),
    ],
)
def test_the_generator_hears_what_is_wrong_and_tries_again(
    project: Path, tmp_path: Path, reply: AIMessage, told: str
) -> None:
    model = ScriptedModel([reply, write()])
    out = tmp_path / "in/out"
    assert generate("imports", 1, model, Suite(out, project), LocalRunner()).tries == 2
    assert told in model.calls[1][-1]["content"]
    assert [path.name for path in tmp_path.rglob("*.py")] == ["whole-kwh.py"]


def test_without_a_usable_task_nothing_is_written(project: Path, tmp_path: Path) -> None:
    spent: list[AIMessage] = []
    model = ScriptedModel([write(grader=NO_TEST)] * 3)
    with pytest.raises(NoCandidateError, match=r"after 3 tries.*pass without the solution"):
        generate("imports", 1, model, Suite(tmp_path / "out", project), LocalRunner(), record=spent.append)
    assert not (tmp_path / "out").exists() and len(spent) == 3


def test_an_existing_task_is_never_replaced(project: Path, tmp_path: Path) -> None:
    suite = Suite(tmp_path, project)
    generate("imports", 1, ScriptedModel([write()]), suite, LocalRunner())
    before = files(tmp_path)
    model = ScriptedModel([write(goal="Something else entirely"), write(id="another")])
    assert generate("imports", 2, model, suite, LocalRunner()).task.id == "another"
    assert before.items() <= files(tmp_path).items()


def test_the_seed_picks_the_rules_and_the_kind_the_template(
    project: Path,
) -> None:
    briefs = {brief("imports", seed, project) for seed in range(30)}
    assert len(briefs) == len(list((project / "docs").glob("rules-*.md")))
    assert len({brief(kind, 1, project) for kind in KINDS}) == len(KINDS)


@pytest.mark.parametrize(
    "text",
    [
        "plain",
        'a "quote"\\',
        "two\nlines\n",
        "\nfirst line empty",
        "it's '''\n",
        "ends in\n'",
        "tab\t\x00\x7f\r\n",
        "é ✓",
    ],
)
def test_any_text_survives_as_toml(text: str) -> None:
    assert tomllib.loads(f"text = {toml_string(text)}") == {"text": text}
    assert tomllib.loads(toml_edits([Edit(file="a.py", old=None, new=text)])) == {
        "edit": [{"file": "a.py", "new": text}]
    }


def test_the_command_writes_a_candidate_with_the_model_of_the_role(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    Path("harness.toml").write_text(
        '[sandbox]\nkind = "local"\n[models.improver]\nprovider = "openai-compatible"\nmodel = "writer"\nbase_url = "http://x"'
    )
    monkeypatch.setattr(cli, "role_model", lambda config, role: ScriptedModel([write()], config.model(role).model))
    command = ["gen-tasks", "--kind", "imports", "--seed", "3", "--generator", "improver", "--project", str(project)]
    assert cli.main(command) == 0
    assert "whole-kwh" in capsys.readouterr().out
    assert "generated with writer, seed 3" in Path("runs/candidates/origins/whole-kwh.toml").read_text()
    monkeypatch.setattr(cli, "role_model", lambda config, role: ScriptedModel([]))
    assert cli.main(command) == 1
    assert "exhausted" in capsys.readouterr().err
