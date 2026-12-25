from pathlib import Path

import pytest

from harness.config import Config, ModelConfig
from harness.results import TOTALS, Outcome, average, noise, results_table, total, write_results
from harness.trace import run_meta

META = run_meta(Config(), "v001")


def test_results_table() -> None:
    outcomes = [
        Outcome("bare", "a", "code", False, "", 10, 60, 1000, calls=8, dollars=0.02, finished=True),
        Outcome("bare", "r", "research", False, "", 4, 60, 2000, calls=4),
        Outcome("full", "a", "code", True, "", 6, 120, 9000, 1, 2, calls=8, dollars=0.01, finished=True),
        Outcome("full", "r", "research", True, "", 8, 120, 12000, 2, 2, calls=10, dollars=0.02, finished=True),
    ]
    table = results_table(outcomes, META, date="2026-11-29")
    assert table.startswith("### Results · harness-coder via ollama · 2026-11-29\n")
    assert (
        "| Harness | Passed | Code | Research | Without a person | Cost | Tokens | Model calls | Steps | Time "
        "| Pass-throughs (total) | Max attempts |" in table
    )
    assert "| bare | **0/2** (0%) | 0/1 | 0/1 | 50% | unknown | 1,500 | 6.0 | 7.0 | 1.0 min | 0 | 1 |" in table
    assert "| full | **2/2** (100%) | 1/1 | 1/1 | 100% | $0.0150 | 10,500 | 9.0 | 7.0 | 2.0 min | 3 | 2 |" in table
    assert "| a | ✗ | ✓ |" in table
    assert "| full | a | 1/1 | 1/1 | $0.0100 | 9,000 | 8.0 | 6.0 | 2.0 min |" in table
    assert "| full | **all** | 2/2 | 2/2 | $0.0300 | 21,000 | 18.0 | 14.0 | 4.0 min |" in table


def test_totals_add_up_per_task_and_per_configuration() -> None:
    runs = [(config, task, n) for config in ("bare", "full") for task in ("a", "b", "c") for n in range(3)]
    outcomes = [
        Outcome(config, task, "code", True, "", i, 7.0 * i, 100 * i, calls=2 * i, dollars=i / 8)
        for i, (config, task, _) in enumerate(runs)
    ]
    for measure in TOTALS:
        for config in ("bare", "full"):
            rows = [o for o in outcomes if o.config == config]
            per_task = [total([o for o in rows if o.task == task], measure) or 0 for task in ("a", "b", "c")]
            assert sum(per_task) == pytest.approx(total(rows, measure)), measure
    assert total(outcomes, "tokens") == 100 * sum(range(18))


def test_noise_comes_from_the_repeats_of_a_task_and_not_from_the_other_tasks() -> None:
    def runs(task: str, *steps: int) -> list[Outcome]:
        return [Outcome("full", task, "code", n > 5, "", n, 60, dollars=None) for n in steps]

    outcomes = [*runs("short", 1, 3), *runs("long", 100, 102)]
    assert average(outcomes, "steps") == 51.5
    assert noise(outcomes, "steps") == pytest.approx(1)  # each task: variance 2; √(2 + 2) / 2 tasks
    assert noise(outcomes, "pass_rate") == noise(outcomes, "minutes") == 0
    assert noise(outcomes, "dollars") is None  # the cost is not known
    table = results_table(outcomes, META)
    assert "(50% ± 0%)" in table and "| 51.5 ± 1.0 |" in table and "| unknown |" in table
    assert "± is the noise" in table and "noise is unknown" not in table


def test_the_noise_of_a_single_run_is_unknown() -> None:
    once, twice = Outcome("full", "a", "code", True, "", 3, 60), Outcome("full", "b", "code", True, "", 4, 60)
    assert noise([once, twice, twice], "steps") is None
    table = results_table([once], META)
    assert "The noise is unknown where no ± is shown" in table and "± is the noise" not in table


def test_every_task_counts_the_same_when_a_stopped_eval_ran_some_more_often() -> None:
    a, b = Outcome("full", "a", "code", True, "", 1, 60), Outcome("full", "b", "code", False, "", 101, 60)
    outcomes = [a, a, a, a, b, b]
    assert (average(outcomes, "steps"), noise(outcomes, "steps")) == (51, 0)
    assert "**4/6** (50% ± 0%)" in results_table(outcomes, META)


def test_tokens_that_the_provider_did_not_count_are_unknown() -> None:
    outcomes = [Outcome("full", "a", "code", True, "", 1, 60, tokens) for tokens in (None, 5)]
    assert average(outcomes, "tokens") is noise(outcomes, "tokens") is total(outcomes, "tokens") is None


def test_results_files_name_the_configurations_and_never_overwrite(tmp_path: Path) -> None:
    outcomes = [Outcome(c, "slugify", "code", True, "", 3, 1.0) for c in ("bare", "full", "bare")]
    meta = run_meta(Config(models={"worker": ModelConfig(model="qwen2.5-coder:3b")}), "v001")
    first = write_results(outcomes, meta, tmp_path)
    second = write_results(outcomes, meta, tmp_path)
    assert first.name.endswith("-qwen2.5-coder-3b-bare+full.md")
    assert second.name.endswith("-qwen2.5-coder-3b-bare+full-2.md")
    assert first.read_text() == second.read_text()


def test_a_results_file_names_the_version_and_the_model_of_every_role(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MODEL_KEY", "key-in-the-name")
    screener = ModelConfig(
        provider="openai-compatible",
        model="key-in-the-name",
        base_url="http://me:pass@box:1234/key-in-the-path/v1?token=abc",
    )
    config = Config(models={"worker": ModelConfig(), "screener": screener})
    outcomes = [Outcome("bare", "a", "code", True, "", 3, 60)]
    text = write_results(outcomes, run_meta(config, "1a2b3c4"), tmp_path).read_text()
    assert text.splitlines()[1:12] == [
        "",
        "Harness version: 1a2b3c4",
        "",
        "| Role | Provider | Model | Endpoint |",
        "|---|---|---|---|",
        "| worker | ollama | harness-coder | http://localhost:11434/v1 |",
        "| reviewer | ollama | harness-coder | http://localhost:11434/v1 |",
        "| improver | ollama | harness-coder | http://localhost:11434/v1 |",
        "| judge | ollama | harness-coder | http://localhost:11434/v1 |",
        "| screener | openai-compatible | [redacted] | http://box:1234 |",
        "",
    ]
