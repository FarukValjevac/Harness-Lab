import json
from pathlib import Path
from typing import Any

import pytest
from scripted import ScriptedModel, call, say

from harness.agent import RunResult
from harness.config import Config, HarnessConfig, SandboxConfig
from harness.evals import EvalConfig, Outcome, load_configs, results_table, run_eval, write_results
from harness.grading import apply_edits, load_suite
from harness.models import RateLimited
from harness.tools.files import Workspace
from harness.tools.shell import LocalRunner
from harness.trace import read_trace

ROOT = Path(__file__).parent.parent
SUITE = load_suite(ROOT / "practice")


def test_configs_override_the_base_harness() -> None:
    configs = {c.name: c.harness for c in load_configs(ROOT / "evals.toml", HarnessConfig())}
    assert configs["full"] == HarnessConfig()
    assert configs["bare"].checks == [] and not configs["bare"].reviewer and not configs["bare"].guides
    assert configs["no-reviewer"].checks == HarnessConfig().checks and not configs["no-reviewer"].reviewer
    assert [c.name for c in load_configs(ROOT / "evals.toml", HarnessConfig(), only=["bare"])] == ["bare"]


def test_eval_runs_grades_and_counts_crashes(tmp_path: Path) -> None:
    def solve(spec: Any, ws: Workspace, *args: Any, **kwargs: Any) -> RunResult:
        if spec.id == "slugify":
            apply_edits(ws.root, SUITE.solution("slugify"))
        if spec.id == "roman":
            raise RuntimeError("model went away")
        return RunResult("done", answer="done")

    config = Config(sandbox=SandboxConfig(kind="local"))
    configs = load_configs(ROOT / "evals.toml", config.harness, only=["bare"])
    outcomes = run_eval(
        SUITE,
        configs,
        config,
        model=ScriptedModel([]),
        out=tmp_path,
        tasks=["slugify", "chunk", "roman"],
        runner=LocalRunner(),
        session=solve,
    )
    assert [(o.task, o.passed) for o in outcomes] == [("chunk", False), ("roman", False), ("slugify", True)]
    assert outcomes[1].detail == "crash: RuntimeError: model went away"
    assert (tmp_path / "results.json").exists()
    trace = read_trace(tmp_path / "bare" / "slugify" / "trace.jsonl")
    assert trace[0]["event"] == "run" and trace[0]["provider"] == "ollama" and trace[0]["model"] == "harness-coder"
    assert all(o.tokens == 0 for o in outcomes)


def test_eval_stops_on_a_rate_limit_and_keeps_finished_runs(tmp_path: Path) -> None:
    def solve(spec: Any, ws: Workspace, *args: Any, **kwargs: Any) -> RunResult:
        if spec.id == "roman":
            return RunResult("rate_limited", reason="rate limit: daily cap")
        return RunResult("done", answer="done")

    config = Config(sandbox=SandboxConfig(kind="local"))
    configs = load_configs(ROOT / "evals.toml", config.harness, only=["bare"])
    with pytest.raises(RateLimited, match="daily cap"):
        run_eval(
            SUITE,
            configs,
            config,
            model=ScriptedModel([]),
            out=tmp_path,
            tasks=["chunk", "roman", "slugify"],
            runner=LocalRunner(),
            session=solve,
        )
    saved = json.loads((tmp_path / "results.json").read_text())
    assert [r["task"] for r in saved] == ["chunk"]


def test_eval_counts_work_the_reviewer_let_through(tmp_path: Path) -> None:
    write, reject = call("write_file", path="new.py", content="x = 1\n"), say('{"verdict": "reject"}')
    approved = [write, say("done"), say('{"verdict": "approve"}')]
    let_through = [write, say("one"), reject, say("two"), reject, say("three")]
    outcomes = run_eval(
        SUITE,
        [EvalConfig("reviewed", HarnessConfig(checks=[], check_after_edit=False))],
        Config(sandbox=SandboxConfig(kind="local")),
        model=ScriptedModel([*approved, *let_through]),
        out=tmp_path,
        tasks=["chunk", "slugify"],
        runner=LocalRunner(),
    )
    assert [(o.task, o.passthroughs) for o in outcomes] == [("chunk", 0), ("slugify", 1)]
    events = [r["event"] for r in read_trace(tmp_path / "reviewed" / "slugify" / "trace.jsonl")]
    assert events.count("review") == 2 and events[-2:] == ["review_passthrough", "stop"]


def test_results_table() -> None:
    outcomes = [
        Outcome("bare", "a", "code", False, "", 10, 60, 1000),
        Outcome("bare", "r", "research", False, "", 4, 60, 2000),
        Outcome("full", "a", "code", True, "", 6, 120, 9000, 1),
        Outcome("full", "r", "research", True, "", 8, 120, 12000, 2),
    ]
    table = results_table(outcomes, "qwen2.5-coder:3b", date="2026-11-29", provider="ollama")
    assert table.startswith("### Results · qwen2.5-coder:3b via ollama · 2026-11-29")
    assert "| Avg tokens | Pass-throughs |" in table
    assert "| bare | **0/2** (0%) | 0/1 | 0/1 | 7.0 | 1.0 min | 1,500 | 0 |" in table
    assert "| full | **2/2** (100%) | 1/1 | 1/1 | 7.0 | 2.0 min | 10,500 | 3 |" in table
    assert "| a | ✗ | ✓ |" in table


def test_results_files_name_the_configurations_and_never_overwrite(tmp_path: Path) -> None:
    outcomes = [Outcome(c, "slugify", "code", True, "", 3, 1.0) for c in ("bare", "full", "bare")]
    first = write_results(outcomes, "qwen2.5-coder:3b", tmp_path)
    second = write_results(outcomes, "qwen2.5-coder:3b", tmp_path)
    assert first.name.endswith("-qwen2.5-coder-3b-bare+full.md")
    assert second.name.endswith("-qwen2.5-coder-3b-bare+full-2.md")
    assert first.read_text() == second.read_text()
