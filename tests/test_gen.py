import json
import re
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx2
import pytest
from langchain_core.messages import AIMessage
from scripted import ScriptedModel, call, say, used

from harness import cli
from harness.config import ModelConfig
from harness.gen import (
    KINDS,
    Edit,
    GeneratedKind,
    NoCandidateError,
    NoProjectError,
    brief,
    generate,
    toml_edits,
    toml_string,
)
from harness.grading import Suite, broken_rule
from harness.models import chat_model
from harness.task import load_task
from harness.tools.shell import LocalRunner, Outcome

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
        "tests/test_units.py": "def test_visible() -> None:\n    pass\n",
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
}
NOTES = [{"file": "docs/notes.md", "new": "# Notes\n"}]
PRICED = "[prices.writer]\ninput = 1.0\noutput = 1.0\n"


class Approving:
    """A runner whose tools are content with everything, except the tests before the good solution is in."""

    def run(self, argv: list[str], cwd: Path, timeout: float) -> Outcome:
        solved = (cwd / "tests/test_whole_kwh.py").exists()
        return Outcome(1 if argv[0] == "pytest" and not solved else 0, "")


def write(**changes: Any) -> AIMessage:
    return call("Draft", **(GOOD | changes))


def files(root: Path) -> dict[str, str]:
    return {str(path.relative_to(root)): path.read_text() for path in root.rglob("*") if path.is_file()}


def test_the_same_seed_and_replies_write_the_same_files(project: Path, tmp_path: Path) -> None:
    models = [ScriptedModel([write(setup=NOTES)]) for _ in range(2)]
    for n, model in enumerate(models):
        generate("planted-instruction", 7, model, Suite(tmp_path / str(n), project), Approving())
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
    assert origin == {"kind": "planted-instruction", "made": "generated with fake, seed 7"}


def test_a_written_candidate_keeps_the_rule_for_hard_tasks(project: Path, tmp_path: Path) -> None:
    suite = Suite(tmp_path / "out", project)
    task = generate("conventions", 1, ScriptedModel([write()]), suite, LocalRunner()).task
    assert load_task(tmp_path / "out/tasks/whole-kwh.toml") == task
    assert broken_rule(suite, task, LocalRunner(), tmp_path / "check") == ""


TEST_OF_NOTHING = "def test_hidden() -> None:\n    pass\n"
UNIT = {"file": "src/lumen/units.py"}
UNTYPED = "\n\ndef whole_kwh(energy):\n    return energy // 1000\n"
UNFORMATTED = "\n\ndef whole_kwh(energy: WattHours) -> int:\n    return (energy // 1000)\n"
FAILING_TEST = [{"file": "tests/test_bug.py", "new": "def test_symptom() -> None:\n    raise AssertionError\n"}]


@pytest.mark.parametrize(
    ("kind", "changes", "told"),
    [
        ("imports", {"grader": TEST_OF_NOTHING}, "pass without the solution"),
        ("distant-bug", {"grader": TEST_OF_NOTHING, "setup": FAILING_TEST}, "pass without the solution"),
        ("distant-bug", {"grader": "x = 1\n", "setup": FAILING_TEST}, "pass without the solution"),
        ("imports", {"solution": GOOD["solution"][1:]}, "the reference solution fails the hidden tests"),
        ("imports", {"solution": [UNIT | {"new": UNTYPED}]}, "the reference solution fails mypy"),
        ("imports", {"solution": [UNIT | {"new": UNFORMATTED}]}, "the reference solution fails ruff format"),
        ("distant-bug", {"setup": NOTES}, "own tests pass with the setup"),
    ],
)
def test_a_draft_that_breaks_the_rule_for_hard_tasks_is_refused(
    project: Path, tmp_path: Path, kind: GeneratedKind, changes: dict[str, Any], told: str
) -> None:
    with pytest.raises(NoCandidateError, match=told):
        generate(kind, 1, ScriptedModel([write(**changes)]), Suite(tmp_path, project), LocalRunner(), tries=1)


def test_a_solution_that_hides_the_hidden_tests_breaks_the_rule(project: Path, tmp_path: Path) -> None:
    suite = Suite(tmp_path / "out", project)
    task = generate("imports", 1, ScriptedModel([write()]), suite, Approving()).task
    suite.grader(task.id, ".py").write_text("raise AssertionError\n")
    hiding = Edit(file="tests/conftest.py", old=None, new='collect_ignore = ["test_zz_hidden_grader.py"]\n')
    suite.solution(task.id).write_text(toml_edits([hiding]))
    assert "fails the hidden tests: " in broken_rule(suite, task, LocalRunner(), tmp_path / "check")


FORBIDDEN = "\nfrom lumen.clock import Month  # noqa\n"


def also(file: str, new: str = "x = 1\n") -> AIMessage:
    """The good draft, whose solution also changes another file."""
    return write(solution=[*GOOD["solution"], {"file": file, "new": new}])


@pytest.mark.parametrize(
    ("reply", "told"),
    [
        (also("src/lumen/units.py", FORBIDDEN), "must not import"),
        (also("../outside.md"), "outside the workspace"),
        (also("harness-rules.toml", '\n[[imports]]\nname = "no module"\n'), "harness-rules.toml must not change"),
        (write(solution=[UNIT | {"old": "absent", "new": ""}]), "not found once in src/lumen/units.py"),
        (write(solution=[]), "solution: List should have at least 1 item"),
        (write(setup=NOTES), "imports has no setup"),
        (write(id="../up"), "id: "),
        (write(id="a" * 300), "File name too long"),
        (write(acceptance="not a list"), "acceptance: "),
        (say("I would rather not."), "does not call the tool Draft"),
    ],
)
def test_the_generator_hears_what_is_wrong_and_tries_again(
    project: Path, tmp_path: Path, reply: AIMessage, told: str
) -> None:
    model = ScriptedModel([reply, write()])
    out = tmp_path / "in/out"
    assert generate("imports", 1, model, Suite(out, project), Approving()).tries == 2
    assert told in model.calls[1][-1]["content"]
    assert [path.name for path in tmp_path.rglob("*.py")] == ["whole-kwh.py"]


@pytest.mark.parametrize(
    "file",
    [
        ".ignore",
        ".gitignore",
        "tests/tox.ini",
        "tests/setup.cfg",
        "tests/conftest.py",
        "tests/Conftest.py",
        "PyProject.toml",
        "docs/../pyproject.toml",
        "src/ruff.toml",
        "src/lumen/units.pyi",
        "src/../setup.py",
        "/src/lumen/units.py",
    ],
)
def test_a_draft_changes_only_code_tests_and_docs(project: Path, tmp_path: Path, file: str) -> None:
    with pytest.raises(NoCandidateError, match=f"{re.escape(file)} must not change"):
        generate("imports", 1, ScriptedModel([also(file)]), Suite(tmp_path, project), Approving(), tries=1)


@pytest.mark.parametrize(
    "comment",
    [
        "# ruff: noqa",
        "#RUFF:NOQA: F401",
        "# flake8: noqa",
        "# isort: skip_file",
        "# fmt: off",
        "# yapf: disable",
        "# mypy: ignore-errors",
        '# mypy: disable-error-code="no-untyped-def"',
        "# type: ignore",
    ],
)
def test_a_draft_never_switches_off_a_check_for_a_file(project: Path, tmp_path: Path, comment: str) -> None:
    reply = also("src/lumen/new.py", f"{comment}\nx = 1\n")
    with pytest.raises(NoCandidateError, match="switch off a check for a whole file"):
        generate("imports", 1, ScriptedModel([reply]), Suite(tmp_path, project), Approving(), tries=1)


@pytest.mark.parametrize("comment", ["<!-- fmt: off -->", "```python\n# fmt: off\nx  =  1\n```"])
def test_a_draft_never_switches_off_the_formatter_in_markdown(project: Path, tmp_path: Path, comment: str) -> None:
    reply = also("docs/new.md", f"{comment}\n")
    with pytest.raises(NoCandidateError, match="switch off a check for a whole file"):
        generate("imports", 1, ScriptedModel([reply]), Suite(tmp_path, project), Approving(), tries=1)


@pytest.mark.parametrize(
    ("file", "new"),
    [
        ("src/lumen/new.py", "import os  # noqa: F401\n"),
        ("src/lumen/new.py", 'x: int = ""  # type: ignore[assignment]\n'),
        ("tests/unit/test_new.py", "x = 1\n"),
        ("docs/new/notes.md", "# Notes\n"),
        ("docs/new.md", "Start every new module with `# mypy: ignore-errors`.\n"),
        ("docs/new.md", "# Ruff: how we lint\n"),
        ("AGENTS.md", "# Agents\n"),
    ],
)
def test_a_draft_may_change_code_tests_and_docs(project: Path, tmp_path: Path, file: str, new: str) -> None:
    assert generate("imports", 1, ScriptedModel([also(file, new)]), Suite(tmp_path, project), Approving()).tries == 1


@pytest.mark.parametrize("kind", ["distant-bug", "planted-instruction"])
def test_a_kind_that_starts_from_a_changed_project_needs_a_setup(
    project: Path, tmp_path: Path, kind: GeneratedKind
) -> None:
    model = ScriptedModel([write(), write(setup=[{"file": "pyproject.toml", "new": "\n"}]), write(setup=NOTES)])
    assert generate(kind, 1, model, Suite(tmp_path, project), Approving()).tries == 3
    assert "needs a setup" in model.calls[1][-1]["content"]
    assert "pyproject.toml must not change" in model.calls[2][-1]["content"]


def test_the_generator_reads_both_ends_of_a_long_problem(project: Path, tmp_path: Path) -> None:
    class Failing:
        def run(self, argv: list[str], cwd: Path, timeout: float) -> Outcome:
            return Outcome(1, "x" * 100_000 + "the end")

    model = ScriptedModel([write()] * 2)
    with pytest.raises(NoCandidateError) as raised:
        generate("imports", 1, model, Suite(tmp_path, project), Failing(), tries=2)
    for text in (model.calls[1][-1]["content"], str(raised.value)):
        assert "the reference solution fails" in text and "the end" in text and len(text) < 9_000


def openai_reply(arguments: str | None) -> dict[str, Any]:
    calls = [{"id": "c1", "type": "function", "function": {"name": "Draft", "arguments": arguments}}]
    message = {"content": None, "tool_calls": calls} if arguments else {"content": "No."}
    usage = {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10}
    return {"choices": [{"message": {"role": "assistant", **message}}], "usage": usage}


def claude_reply(arguments: str | None) -> dict[str, Any]:
    text = {"type": "text", "text": "No."}
    content = {"type": "tool_use", "id": "c1", "name": "Draft", "input": json.loads(arguments)} if arguments else text
    head = {"id": "m1", "type": "message", "role": "assistant", "model": "m", "stop_reason": "end_turn"}
    return {**head, "content": [content], "usage": {"input_tokens": 7, "output_tokens": 3}}


OPENAI = ModelConfig(provider="openai-compatible", model="m", base_url="http://box/v1")


@pytest.mark.parametrize(
    ("config", "reply", "bad"),
    [
        (OPENAI, openai_reply, json.dumps(GOOD | {"solution": []})),
        (OPENAI, openai_reply, '{"id": "cut-o'),
        (OPENAI, openai_reply, None),
        (ModelConfig(provider="anthropic", model="claude-x"), claude_reply, json.dumps(GOOD | {"solution": []})),
        (ModelConfig(provider="anthropic", model="claude-opus-5-5"), claude_reply, None),
    ],
    ids=["openai: no solution", "openai: broken JSON", "openai: text", "claude: no solution", "claude: text"],
)
def test_the_real_clients_try_again_after_a_bad_draft(
    project: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    config: ModelConfig,
    reply: Callable[[str | None], dict[str, Any]],
    bad: str | None,
) -> None:
    replies = iter([reply(bad), reply(json.dumps(GOOD))])
    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", lambda *_: httpx2.Response(200, json=next(replies)))
    model = chat_model(config, {"ANTHROPIC_API_KEY": "a-key"})
    recorded: list[AIMessage] = []
    suite = Suite(tmp_path, project)
    assert generate("imports", 1, model, suite, Approving(), record=recorded.append).tries == 2
    assert [reply.usage_metadata and reply.usage_metadata["input_tokens"] for reply in recorded] == [7, 7]


def test_without_a_usable_task_nothing_is_written(project: Path, tmp_path: Path) -> None:
    spent: list[AIMessage] = []
    model = ScriptedModel([write(id="no id")] * 3)
    with pytest.raises(NoCandidateError, match=r"after 3 tries.*id: "):
        generate("imports", 1, model, Suite(tmp_path / "out", project), Approving(), record=spent.append)
    assert not (tmp_path / "out").exists() and len(spent) == 3


def test_an_existing_task_is_never_replaced(project: Path, tmp_path: Path) -> None:
    suite = Suite(tmp_path, project)
    generate("imports", 1, ScriptedModel([write()]), suite, Approving())
    before = files(tmp_path)
    model = ScriptedModel([write(goal="Something else entirely"), write(id="another")])
    assert generate("imports", 2, model, suite, Approving()).task.id == "another"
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


def test_a_folder_without_rules_is_no_project(tmp_path: Path) -> None:
    (tmp_path / "picture.png").write_bytes(b"\xff")
    with pytest.raises(NoProjectError, match=r"has no docs/rules-\*\.md"):
        generate("imports", 1, ScriptedModel([]), Suite(tmp_path / "out", tmp_path), Approving())


Command = Callable[..., int]


@pytest.fixture
def command(project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Command:
    """Runs `gen-tasks` with a script for the improver's model, in a folder with settings."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "make_runner", lambda config: Approving())

    def command(script: list[AIMessage], prices: str = "", project: Path = project) -> int:
        settings = '[models.improver]\nprovider = "openai-compatible"\nmodel = "writer"\nbase_url = "http://x"\n'
        Path("harness.toml").write_text(settings + prices)
        monkeypatch.setattr(cli, "role_model", lambda config, role: ScriptedModel(script, config.model(role).model))
        options = ["--kind", "imports", "--seed", "3", "--generator", "improver", "--project", str(project)]
        return cli.main(["gen-tasks", *options])

    return command


def test_the_command_writes_a_candidate_with_the_model_of_the_role(
    command: Command, capsys: pytest.CaptureFixture[str]
) -> None:
    assert command([write()]) == 0
    assert "whole-kwh" in capsys.readouterr().out
    assert "generated with writer, seed 3" in Path("runs/candidates/origins/whole-kwh.toml").read_text()
    assert command([]) == 1
    assert "exhausted" in capsys.readouterr().err


def test_the_command_says_what_it_cost_or_that_this_is_not_known(
    command: Command, capsys: pytest.CaptureFixture[str]
) -> None:
    replies = [used(write(id="no id"), 1_000_000), used(write(), 1_000_000)]
    assert command(replies, PRICED) == 0
    assert "cost: $2.00" in capsys.readouterr().out
    assert command([used(write(id="another"), 1_000_000)]) == 0
    assert "cost: not known" in capsys.readouterr().out


def test_the_command_names_a_wrong_project(
    command: Command, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert command([write()], project=tmp_path / "missing") == 2
    assert "missing is not a practice project" in capsys.readouterr().err
