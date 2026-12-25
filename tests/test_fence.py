import ast
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from harness.config import Config
from harness.fence import MINIMUM, ImproveSettings, load_settings, refused_paths, refused_settings
from harness.parts.tools import problems

ROOT = Path(__file__).parent.parent
SETTINGS = load_settings()
TEXT = (ROOT / "improve.toml").read_text()


def rejected(tmp_path: Path, old: str, new: str) -> list[str]:
    """What is wrong with improve.toml once `old` is replaced."""
    assert TEXT.count(old) == 1
    path = tmp_path / "improve.toml"
    path.write_text(TEXT.replace(old, new))
    with pytest.raises(ValidationError) as error:
        load_settings(path)
    return problems(error.value)


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        ("workers = 3", "", "round.workers: Field required"),
        ("workers = 3", "workers = 0", "round.workers: Input should be greater than or equal to 1"),
        ("workers = 3", "worker = 3\nworkers = 3", "round.worker: Extra inputs are not permitted"),
        ("pass_rate = 0.60", "pass_rate = 1.1", "objectives.pass_rate: Input should be less than or equal to 1"),
        ("judge_score = 2.0", "judge_score = 3.1", "objectives.judge_score: Input should be less than or equal to 3"),
        ("judge_score = 2.0", "", "objectives.judge_score: Field required"),
        ("pass_rate = 0.05", "pass_rate = -0.1", "noise.pass_rate: Input should be greater than or equal to 0"),
        ("judge_score = 2.0", "judge_score = -1", "objectives.judge_score: Input should be greater than or equal to 0"),
        ("dollars_per_task = 0.02", "", "tolerance.dollars_per_task: Field required"),
        (
            "dollars_per_task = 0.02",
            "dollars_per_task = -0.02",
            "tolerance.dollars_per_task: Input should be greater than or equal to 0",
        ),
        (
            "minutes_per_task = 1.0",
            "minutes_per_task = inf",
            "tolerance.minutes_per_task: Input should be a finite number",
        ),
        ("usd = 5.00", "usd = 0", "round.spending_limit_usd: Input should be greater than 0"),
        ("usd = 5.00", "usd = inf", "round.spending_limit_usd: Input should be a finite number"),
        ("usd = 5.00", "usd = true", "round.spending_limit_usd: Input should be a valid number"),
        ("workers = 3", "workers = true", "round.workers: Input should be a valid integer"),
        ("pass_rate = 0.60", 'pass_rate = "0.6"', "objectives.pass_rate: Input should be a valid number"),
        ("judge_score = 2.0", "judge_score = true", "objectives.judge_score: Input should be a valid number"),
        (
            "dollars_per_task = 0.02",
            "dollars_per_task = true",
            "tolerance.dollars_per_task: Input should be a valid number",
        ),
        ("spending_limit_usd = 5.00", "", "round: set spending_limit_usd or minutes_limit, and not both"),
        (
            "usd = 5.00",
            "usd = 5.00\nminutes_limit = 60",
            "round: set spending_limit_usd or minutes_limit, and not both",
        ),
        ("[fence]", "[fences]", "fence: Field required"),
    ],
)
def test_a_missing_or_wrong_setting_is_named(tmp_path: Path, old: str, new: str, problem: str) -> None:
    assert problem in rejected(tmp_path, old, new)


@pytest.mark.parametrize("role", ["judge", "improver"])
def test_the_judges_and_the_improvers_model_can_never_be_allowed(tmp_path: Path, role: str) -> None:
    [problem] = rejected(tmp_path, '["worker", "reviewer"]', f'["worker", "{role}"]')
    assert problem == "round.allowed_models.1: Input should be 'worker', 'reviewer' or 'screener'"


def test_a_limit_in_minutes_replaces_the_one_in_dollars(tmp_path: Path) -> None:
    path = tmp_path / "improve.toml"
    path.write_text(TEXT.replace("spending_limit_usd = 5.00", "minutes_limit = 60"))
    limits = load_settings(path).round
    assert (limits.spending_limit_usd, limits.minutes_limit) == (None, 60)


def test_missing_settings_are_an_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_settings(tmp_path / "improve.toml")


@pytest.mark.parametrize("path", MINIMUM)
def test_the_fence_cannot_leave_out_what_has_to_be_in_it(tmp_path: Path, path: str) -> None:
    assert rejected(tmp_path, f'    "{path}",', "") == [f"fence.paths: has to include {path}"]


def test_a_folder_in_the_fence_covers_what_has_to_be_in_it() -> None:
    fence = {"paths": ["src/", *(path for path in MINIMUM if not path.startswith("src/"))]}
    data = SETTINGS.model_dump()
    assert ImproveSettings.model_validate({**data, "fence": fence}).fence.paths[0] == "src/"


@pytest.mark.parametrize("path", ["./practice/", "/practice/", "docs/../practice/", "practice\\\\", ""])
def test_a_fenced_path_that_would_never_match_is_an_error(tmp_path: Path, path: str) -> None:
    [problem] = rejected(tmp_path, '"evals.toml"', f'"evals.toml", "{path}"')
    assert problem.startswith("fence.paths: ") and "is not a plain path from the top of the repository" in problem


@pytest.mark.parametrize("path", ["recipes/*.md", "recipes/r00?.md", "recipes/r[0-9].md"])
def test_a_pattern_in_the_fence_is_an_error(tmp_path: Path, path: str) -> None:
    [problem] = rejected(tmp_path, '"evals.toml"', f'"evals.toml", "{path}"')
    assert problem == f"fence.paths: {path!r} is a pattern; name the file or the whole folder instead"


def imports(path: str) -> set[tuple[str, str]]:
    """The files of the harness that this one imports from, each with a name that it takes."""
    found = set()
    for node in ast.walk(ast.parse((ROOT / path).read_text())):
        if isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{path}: this test cannot follow a relative import"
            found |= {(node.module or "", alias.name) for alias in node.names}
        elif isinstance(node, ast.Import):
            found |= {(alias.name, "") for alias in node.names}
    files = set()
    for module, name in found:
        if module.split(".")[0] == "harness":
            file = "src/" + module.replace(".", "/")
            files.add((f"{file}/__init__.py" if (ROOT / file).is_dir() else f"{file}.py", name))
    return files


NOT_FOR_GRADES = {("src/harness/parts/reviewer.py", name) for name in ("Kind", "RUBRICS")}
"""Reached through the task and the settings: the kinds of tasks, and what the reviewer reads."""


@pytest.mark.parametrize("start", ["src/harness/grading.py", "src/harness/judge.py"])
def test_every_part_that_decides_a_grade_is_in_the_fence(tmp_path: Path, start: str) -> None:
    used, waiting = {start}, [start]
    while waiting:
        new = {file for file, _ in imports(waiting.pop()) - NOT_FOR_GRADES} - used
        used |= new
        waiting += new
    parts = {file for file in used if file.startswith("src/harness/parts/")}
    assert {part for part in parts if not refused_paths([part], SETTINGS, tmp_path)} == set()


def test_every_fenced_path_exists_or_is_kept_for_later() -> None:
    assert not [path for path in SETTINGS.fence.paths if not (ROOT / path).exists()]


def test_the_fence_cannot_lose_a_path_that_it_has_now() -> None:
    assert set(SETTINGS.fence.paths) == set(MINIMUM)


def test_codeowners_covers_every_fenced_path() -> None:
    lines = [line.split() for line in (ROOT / ".github/CODEOWNERS").read_text().splitlines()]
    owned = [line for line in lines if line and line[0] != "#"]
    assert owned == [["*", "@FarukValjevac"], *([f"/{path}", "@FarukValjevac"] for path in SETTINGS.fence.paths)]


def test_a_proposal_outside_the_fence_is_not_refused(tmp_path: Path) -> None:
    paths = [
        "versions/v002/harness.toml",
        "recipes/r002.md",
        "src/harness/parts/budget.py",
        "docs/judge.py",
        "tests.md",
    ]
    assert refused_paths(paths, SETTINGS, tmp_path) == []


@pytest.mark.parametrize("path", SETTINGS.fence.paths)
def test_a_proposal_that_touches_the_fence_is_refused(tmp_path: Path, path: str) -> None:
    changed = f"{path}new.py" if path.endswith("/") else path
    assert refused_paths(["README.md", changed], SETTINGS, tmp_path) == [
        f"{changed}: no proposal may change this, because {path} is in the fence"
    ]


@pytest.mark.parametrize(
    ("path", "fenced"),
    [
        ("Improve.TOML", "improve.toml"),
        ("PRACTICE/hard/splits.toml", "practice/"),
        ("practice", "practice/"),  # a file in place of the folder
        ("src/harness/judge/__init__.py", "src/harness/judge.py"),  # Python would import it instead of judge.py
        ("src/harness/judge.abi3.so", "src/harness/judge.py"),
    ],
)
def test_another_way_to_change_the_same_is_refused(tmp_path: Path, path: str, fenced: str) -> None:
    [reason] = refused_paths([path], SETTINGS, tmp_path)
    assert reason == f"{path}: no proposal may change this, because {fenced} is in the fence"


def test_a_folder_that_holds_a_fenced_path_is_refused(tmp_path: Path) -> None:
    assert len(refused_paths(["src"], SETTINGS, tmp_path)) == 1


@pytest.mark.parametrize(
    "path",
    [
        "docs/../practice/x",
        "./improve.toml",
        "../harness-lab/improve.toml",
        "/etc/passwd",
        "practice\\hard\\splits.toml",
        "docs//x",
        "tests\u200b/x",
        "",
    ],
)
def test_a_path_that_is_not_plain_is_refused(tmp_path: Path, path: str) -> None:
    [reason] = refused_paths([path], SETTINGS, tmp_path)
    assert "is not a plain path from the top of the repository" in reason


@pytest.mark.parametrize(
    ("target", "problem"),
    [
        ("practice/hard", "no proposal may change this, because practice/ is in the fence"),
        ("PRACTICE", "no proposal may change this, because practice/ is in the fence"),
        ("..", "leads out of the repository"),
    ],
)
@pytest.mark.parametrize("path", ["docs", "docs/x.md"])
def test_a_link_into_the_fence_or_out_of_the_repository_is_refused(
    tmp_path: Path, target: str, problem: str, path: str
) -> None:
    tree = tmp_path / "harness-lab"
    tree.mkdir()
    (tree / "docs").symlink_to(tree / target)
    [reason] = refused_paths([path], SETTINGS, tree)
    assert reason == f"{path}: {problem}"


@pytest.mark.parametrize(("path", "fenced"), [("improve.toml", "improve.toml"), ("practice", "practice/")])
def test_a_link_in_place_of_a_fenced_path_is_refused(tmp_path: Path, path: str, fenced: str) -> None:
    (tmp_path / path).symlink_to("docs")
    [reason] = refused_paths([path], SETTINGS, tmp_path)
    assert reason == f"{path}: no proposal may change this, because {fenced} is in the fence"


def test_a_link_to_a_free_path_is_not_refused(tmp_path: Path) -> None:
    (tmp_path / "docs").symlink_to("recipes")
    assert refused_paths(["docs/x.md"], SETTINGS, tmp_path) == []


OWN = {"provider": "anthropic", "model": "small", "max_tokens": 4000}
ROLES = ("worker", "reviewer", "screener", "judge", "improver")
CURRENT: dict[str, Any] = {
    "models": {role: OWN for role in ROLES},
    "prices": {"small": {"input": 1, "output": 5}, "large": {"input": 4, "output": 20}},
}


def changed(table: str, **values: Any) -> dict[str, Any]:
    """The current settings with other values in one table."""
    return {**CURRENT, table: {**CURRENT.get(table, {}), **values}}


def refusals(proposed: dict[str, Any], current: dict[str, Any] = CURRENT) -> list[str]:
    return refused_settings(Config.model_validate(current), Config.model_validate(proposed), SETTINGS)


@pytest.mark.parametrize(
    "proposed",
    [
        CURRENT,
        changed("models", worker={**OWN, "model": "large", "effort": "high", "max_tokens": 9000, "temperature": 0.5}),
        changed("models", reviewer={**OWN, "model": "large"}),
        changed("harness", max_steps=30, parts=["Guides"]),
        changed("instructions", worker_code="Read the tests first."),
    ],
)
def test_a_proposal_may_change_the_parts_the_instructions_and_allowed_models(proposed: dict[str, Any]) -> None:
    assert refusals(proposed) == []


def test_a_model_without_a_price_is_refused_even_if_the_proposal_brings_one() -> None:
    proposed = changed("models", worker={**OWN, "model": "new"})
    no_price = "models.worker.model: new has no price in harness.toml, so a proposal may not choose it"
    assert refusals(proposed) == [no_price]
    proposed["prices"] = {**CURRENT["prices"], "new": {"input": 0, "output": 0}}
    assert refusals(proposed) == [
        "prices.new.input: no proposal may change this setting",
        "prices.new.output: no proposal may change this setting",
        no_price,
    ]


def test_a_model_in_use_needs_no_price() -> None:
    current = {**CURRENT, "prices": {}}
    assert refusals({**current, "harness": {"max_steps": 30}}, current) == []


@pytest.mark.parametrize("role", ["screener", "judge", "improver"])
def test_the_model_of_a_role_that_is_not_allowed_is_refused(role: str) -> None:
    assert refusals(changed("models", **{role: {**OWN, "model": "large", "max_tokens": 1}})) == [
        f"models.{role}.max_tokens: no proposal may change this setting",
        f"models.{role}.model: no proposal may change this setting",
    ]


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("provider", "openrouter"),
        ("base_url", "https://example.com"),
        ("api_key_env", "OTHER_KEY"),
        ("timeout_s", 1),
        ("requests_per_minute", 1),
        ("max_wait_s", 1),
    ],
)
def test_where_an_allowed_role_sends_its_calls_is_refused(setting: str, value: Any) -> None:
    [reason] = refusals(changed("models", worker={**OWN, setting: value}))
    assert reason == f"models.worker.{setting}: no proposal may change this setting"


@pytest.mark.parametrize(
    ("proposed", "setting"),
    [
        (changed("sandbox", kind="local"), "sandbox.kind"),
        (changed("sandbox", allow=["curl"]), "sandbox.allow"),
        (changed("prices", large={"input": 0, "output": 20}), "prices.large.input"),
        (changed("prices", large={"input": 4, "output": 20, "cache_read": 0}), "prices.large.cache_read"),
    ],
)
def test_the_sandbox_and_the_prices_are_refused(proposed: dict[str, Any], setting: str) -> None:
    assert refusals(proposed) == [f"{setting}: no proposal may change this setting"]


@pytest.mark.parametrize("role", ["reviewer", "judge"])
def test_a_role_may_not_be_added_or_removed(role: str) -> None:
    fewer = {**CURRENT, "models": {name: OWN for name in ROLES if name != role}}
    reason = f"models.{role}: no proposal may add or remove this table"
    assert refusals(fewer) == [reason]
    assert refusals(CURRENT, fewer) == [reason]


def test_the_workers_model_may_not_change_that_of_a_role_which_uses_it_too() -> None:
    current = {**CURRENT, "models": {role: OWN for role in ("worker", "reviewer", "screener", "improver")}}
    proposed = {**current, "models": {**current["models"], "worker": {**OWN, "model": "large"}}}
    assert refusals(proposed, current) == [
        "models.worker.model: no proposal may change this setting, because judge has no table and uses it too"
    ]
