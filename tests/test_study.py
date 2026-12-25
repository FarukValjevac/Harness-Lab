"""`harness study` with fake models: no call goes to a real one."""

from collections.abc import Callable
from dataclasses import replace
from functools import partial
from itertools import cycle
from pathlib import Path
from threading import Barrier, Thread
from typing import Any

import pytest
from scripted import ScriptedModel

from harness.agent import RunResult
from harness.cli import main
from harness.config import Config, ModelConfig, Price
from harness.evals import EvalConfig, EvalStopped, load_configs, run_eval
from harness.results import Outcome
from harness.study import Limit, load_models, study_text, unpriced
from harness.trace import run_meta

ROOT = Path(__file__).parent.parent
MODELS = """
[models.small]
model = "small"
context_tokens = 5000
[models.large]
model = "large"
"""
GRADER = """from pathlib import Path


def test_it() -> None:
    assert Path("done.py").exists()
"""
CONFIGS = load_configs(ROOT / "evals.toml", Config().harness, ["bare", "full", "no-guides"])
FULL = CONFIGS[1]


def outcome(config: str, task: str, passed: bool, dollars: float | None = 0.01, judge: float | None = 0.0) -> Outcome:
    return Outcome(config, task, "code", passed, "", 1, 1.0, dollars=dollars, judge_dollars=judge)


@pytest.fixture
def study(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., tuple[int, str]]:
    """Runs a study in a repository with two held-out tasks; gives its exit code and its results file."""
    suite = tmp_path / "practice/hard"
    for folder in ("tasks", "workspace/tests", "held-out/graders"):
        (suite / folder).mkdir(parents=True)
    for name in ("a", "b"):
        (suite / f"tasks/{name}.toml").write_text(
            f'id = "{name}"\ngoal = "Write the module done"\nacceptance = ["done"]\n'
        )
        (suite / f"held-out/graders/{name}.py").write_text(GRADER)
    (suite / "workspace/tests/test_nothing.py").touch()
    (suite / "splits.toml").write_text('eval = []\nheld-out = ["a", "b"]\ntiny = []\n')
    (tmp_path / "harness.toml").write_text('[sandbox]\nkind = "local"\n')
    (tmp_path / "study.toml").write_text(MODELS)
    monkeypatch.chdir(tmp_path)

    def session(task: Any, ws: Any, config: Config, model: Any, **_: Any) -> RunResult:
        """The large model does every task, the small one only with the guides."""
        if model.name == "large" or "Guides" in config.harness.parts:
            (ws.root / "done.py").write_text("")
        return RunResult("done", steps=1)

    monkeypatch.setattr("harness.cli.run_eval", partial(run_eval, session=session))
    monkeypatch.setattr("harness.models.chat_model", lambda table, env: ScriptedModel([], name=table.model))

    def run(*options: str) -> tuple[int, str]:
        command = ["study", "--models", "small,large", "--configs", str(ROOT / "evals.toml"), *options]
        status = main(command)
        files = sorted((tmp_path / "results").glob("*-study-*.md"))
        return status, files[-1].read_text() if files else ""

    return run


def rows(text: str, title: str) -> list[list[str]]:
    """The cells of the first table after a heading."""
    lines = text.split(f"## {title}", 1)[1].splitlines()
    first = next(n for n, line in enumerate(lines) if line.startswith("|"))
    found = []
    for line in lines[first:]:
        if not line.startswith("|"):
            break
        found.append([cell.strip() for cell in line.strip("|").split("|")])
    return [found[0], *found[2:]]


def test_a_study_writes_what_each_part_adds_to_each_model(study: Callable[..., tuple[int, str]]) -> None:
    status, text = study("--only", "bare,full,no-guides", "--repeat", "2", "--workers", "4")
    assert status == 0
    assert rows(text, "What each part adds") == [
        ["Without", "small", "large"],
        ["Guides, CheckGate, CitationGuard, Reviewer, ContextReset (`bare`)", "+100 ± 0", "+0 ± 0"],
        ["Guides (`no-guides`)", "+100 ± 0", "+0 ± 0"],
    ]
    assert rows(text, "Passed, and dollars per passed task") == [
        ["Harness", "small", "large"],
        ["bare", "0% · none passed", "100% · $0.0000"],
        ["full", "100% · $0.0000", "100% · $0.0000"],
        ["no-guides", "0% · none passed", "100% · $0.0000"],
    ]
    assert "## small · small via ollama" in text and "## large · large via ollama" in text
    assert text.count("· split held-out") == 2
    command = "harness study --models small,large --split held-out --repeat 2 --only bare,full,no-guides --workers 4"
    assert f"- Command: `{command}`" in text and "- Machine: " in text
    assert "Not complete" not in text


def replace_runs(monkeypatch: pytest.MonkeyPatch, run: Callable[..., Outcome]) -> None:
    def run_one(*args: Any) -> Outcome:
        args[5].mkdir(parents=True)
        return run(*args)

    monkeypatch.setattr("harness.evals.run_one", run_one)


def costing(dollars: list[float], monkeypatch: pytest.MonkeyPatch, stop: type[BaseException] | None = None) -> None:
    """Every run passes and costs the next amount. After the last one, `stop` is raised, or the amounts start again."""
    amounts = iter(dollars) if stop else cycle(dollars)

    def run_one(suite: Any, task: Any, config: EvalConfig, *_: Any) -> Outcome:
        if (cost := next(amounts, None)) is None and stop:
            raise stop
        return replace(outcome(config.name, task.id, True, cost), finished=True)

    replace_runs(monkeypatch, run_one)


def test_the_limit_is_for_the_whole_study(
    study: Callable[..., tuple[int, str]], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    costing([0.12], monkeypatch)
    status, text = study("--only", "full,no-guides", "--limit-usd", "0.7")
    assert status == 0
    assert "$0.60 spent" in capsys.readouterr().out
    # four runs of the small model and one of the large: a sixth would not fit
    assert rows(text, "What each part adds")[1:] == [["Guides (`no-guides`)", "+0", "–"]]
    assert "Not complete: paused after 5 runs: the limit of $0.7 has no room for more runs" in text


def test_the_workers_share_the_limit(study: Callable[..., tuple[int, str]], monkeypatch: pytest.MonkeyPatch) -> None:
    shares = []

    def run(suite: Any, task: Any, config: EvalConfig, *_: Any) -> Outcome:
        shares.append(config.harness.max_dollars)
        return replace(outcome(config.name, task.id, True, 0.0), finished=True)

    replace_runs(monkeypatch, run)
    study("--only", "full", "--limit-usd", "0.6", "--workers", "2")
    assert shares == [pytest.approx(0.3)] * 4


def test_results_are_written_before_anything_is_printed(
    study: Callable[..., tuple[int, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    def closed(*text: object, **_: Any) -> None:
        if any("stopped after" in str(part) for part in text):
            raise BrokenPipeError

    costing([0.1, 0.1], monkeypatch, stop=KeyboardInterrupt)
    monkeypatch.setattr("builtins.print", closed)
    with pytest.raises(BrokenPipeError):
        study("--only", "full")
    [file] = Path("results").iterdir()
    assert "Not complete: stopped after 2 runs" in file.read_text()


def test_each_model_reads_as_much_as_its_table_says(
    study: Callable[..., tuple[int, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = set()

    def run_one(suite: Any, task: Any, config: EvalConfig, own: Config, *_: Any) -> Outcome:
        seen.add((own.model().model, config.harness.context_tokens))
        return outcome(config.name, task.id, True)

    replace_runs(monkeypatch, run_one)
    study("--only", "full")
    assert seen == {("small", 5000), ("large", Config().harness.context_tokens)}


@pytest.mark.parametrize("name", ["org/small", "..", "a b"])
def test_a_name_that_cannot_be_part_of_a_file_name_is_refused(tmp_path: Path, name: str) -> None:
    path = tmp_path / "study.toml"
    path.write_text(f'[models."{name}"]\nmodel = "small"\n')
    with pytest.raises(ValueError, match="file names"):
        load_models(path, [name], Config())


def test_nothing_starts_with_a_limit_that_cannot_be_kept(
    study: Callable[..., tuple[int, str]], capsys: pytest.CaptureFixture[str]
) -> None:
    Path("study.toml").write_text('[models.small]\nprovider = "anthropic"\nmodel = "some-claude"\n')
    status, text = study("--models", "small", "--limit-usd", "1")
    assert (status, text) == (2, "")
    assert "price in harness.toml for some-claude" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("options", "message"),
    [
        (["--models", "tiny-one"], "no [models.tiny-one]; it has small, large"),
        (["--models", ","], "nothing to run"),
        (["--only", "nope"], "nothing to run"),
        (["--split", "tiny"], "nothing to run"),
    ],
)
def test_a_study_of_nothing_is_an_error(
    study: Callable[..., tuple[int, str]], capsys: pytest.CaptureFixture[str], options: list[str], message: str
) -> None:
    assert study(*options) == (2, "")
    assert message in capsys.readouterr().err


@pytest.mark.parametrize("limit", ["0", "-1", "nan", "inf", "much"])
def test_a_limit_is_an_amount(study: Callable[..., tuple[int, str]], limit: str) -> None:
    with pytest.raises(SystemExit):
        study("--limit-usd", limit)


def test_a_study_whose_last_run_passes_the_limit_is_complete() -> None:
    limit = Limit(0.2, runs=2)
    for cost in (0.1, 0.15):
        limit.start(FULL)
        limit.add(replace(outcome("full", "a", True, cost), finished=True))
    assert limit.spent == pytest.approx(0.25)


@pytest.mark.parametrize(("dollars", "judge"), [(None, 0.0), (0.1, None)])
def test_an_unknown_cost_stops_a_study_with_a_limit(dollars: float | None, judge: float | None) -> None:
    run = replace(outcome("full", "a", True, dollars, judge), finished=True)
    limited, free = Limit(1.0, runs=9), Limit(None, runs=9)
    limited.start(FULL)
    with pytest.raises(EvalStopped, match="not known"):
        limited.add(run)
    assert free.start(FULL) == FULL
    free.add(run)


def in_threads(limit: Limit, count: int) -> list[EvalConfig]:
    """What the limit gives to runs that start in threads of their own."""
    found: list[EvalConfig] = []
    ready = Barrier(count)

    def start() -> None:
        ready.wait()  # all alive at once, so that no two have the same thread id
        found.append(limit.start(FULL))
        ready.wait()

    threads = [Thread(target=start) for _ in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return found


def test_a_run_may_spend_its_share_of_what_is_left() -> None:
    limit = Limit(1.0, runs=9)
    assert limit.start(FULL).harness.max_dollars == 1.0
    limit.add(replace(outcome("full", "a", True, 0.25), finished=True))
    assert limit.start(FULL).harness.max_dollars == 0.75
    shares = [config.harness.max_dollars for config in in_threads(Limit(1.0, runs=9, workers=4), 4)]
    assert shares == [pytest.approx(0.25)] * 4


def test_a_lower_limit_of_the_configuration_stays() -> None:
    own = replace(FULL, harness=FULL.harness.model_copy(update={"max_dollars": 0.1}))
    limit = Limit(1.0, runs=9)
    assert limit.start(own) == own
    limit.add(outcome("full", "a", False, 0.1))  # ended by its own limit, which is a result
    assert limit.cut_short == []


def test_a_run_that_the_limit_ended_is_no_result(
    study: Callable[..., tuple[int, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    def run_one(suite: Any, task: Any, config: EvalConfig, *_: Any) -> Outcome:
        costs = {"a": 0.1, "b": config.harness.max_dollars}
        return replace(outcome(config.name, task.id, task.id == "a", costs[task.id]), finished=task.id == "a")

    replace_runs(monkeypatch, run_one)
    _, text = study("--models", "small", "--only", "full", "--limit-usd", "1")
    assert "the limit of $1 ended a run ($1.00 spent)" in text
    assert rows(text, "Passed, and dollars per passed task")[1] == ["full", "– · –"]
    assert "| 1/1 |" in text and "0/1" not in text


def test_a_model_of_a_study_replaces_only_the_worker(tmp_path: Path) -> None:
    path = tmp_path / "study.toml"
    path.write_text(MODELS)
    judge = ModelConfig(model="judge")
    found = load_models(path, ["small", "large"], Config(models={"worker": ModelConfig(), "judge": judge}))
    assert [own.model().model for own in found.values()] == ["small", "large"]
    assert [own.model("judge") for own in found.values()] == [judge, judge]
    assert found["small"].harness.context_tokens == 5000
    assert found["large"].harness.context_tokens == Config().harness.context_tokens
    path.write_text("[models.small]\nmodell = 1\n")
    with pytest.raises(ValueError, match=r"\[models.small\].*modell"):
        load_models(path, ["small"], Config())


def test_the_models_of_the_repository_are_valid() -> None:
    assert set(load_models(ROOT / "study.toml", ["harness-coder", "haiku"], Config())) == {"harness-coder", "haiku"}


def test_only_the_roles_of_a_study_need_a_price() -> None:
    hosted = ModelConfig(provider="anthropic", model="a")
    config = Config(models={"worker": ModelConfig(), "improver": hosted})
    assert unpriced(config, ["worker", "judge"]) == []
    config = Config(models={"worker": ModelConfig(), "judge": hosted})
    assert unpriced(config, ["worker", "judge"]) == ["a"]
    assert unpriced(config, ["worker"]) == []
    assert unpriced(config.model_copy(update={"prices": {"a": Price(input=1, output=1)}}), ["judge"]) == []


def test_the_noise_of_a_difference_comes_from_both_sides() -> None:
    [_, full, no_guides] = CONFIGS
    runs = [outcome("full", "a", True), outcome("full", "a", False), outcome("full", "b", True)]
    runs += [outcome("full", "b", True), *(outcome("no-guides", task, False) for task in "aabb")]
    meta = run_meta(Config(), "v001")
    text = study_text(
        [full, no_guides], {"m": runs}, {"m": meta}, tasks=2, repeat=2, workers=1, ending="", command="harness study"
    )
    # one of two tasks varies by 0.71 (standard deviation): 0.35 for the average of both, a √2 less for two runs
    assert rows(text, "What each part adds")[1] == ["Guides (`no-guides`)", "+75 ± 25"]
