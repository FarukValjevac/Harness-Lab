"""Costs are read from real provider payloads: the clients are real, only the transport under them is replaced."""

from pathlib import Path
from typing import Any

import httpx
import httpx2
import pytest
from conftest import without
from langchain_core.messages import AIMessage
from pydantic import ValidationError
from scripted import ScriptedModel, call, say, used

from harness.agent import run_session
from harness.config import Config, HarnessConfig, ModelConfig, Price, load_config
from harness.cost import call_record
from harness.job import Job, run_job
from harness.models import chat_model
from harness.task import TaskSpec
from harness.tools.files import Workspace
from harness.tools.shell import LocalRunner
from harness.trace import Tracer, read_trace, render_html, summarize_trace

KEYS = {"ANTHROPIC_API_KEY": "a-key", "OPENROUTER_API_KEY": "o-key"}
PRICES = {"m": Price(input=2, output=10), "judge": Price(input=1, output=1)}
OPENAI = {"provider": "openai-compatible", "base_url": "http://box/v1"}
OPENROUTER = {"provider": "openrouter"}
TOKENS = {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100}


def record(monkeypatch: pytest.MonkeyPatch, answer: dict[str, Any], prices: Any = PRICES, **config: Any) -> Any:
    """What is recorded for one call, when the provider sends `answer`."""
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda *_: httpx.Response(200, json=answer))
    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", lambda *_: httpx2.Response(200, json=answer))
    model = chat_model(ModelConfig.model_validate({"model": "m", **config}), KEYS)
    return call_record(model, model.invoke("x"), prices)


def completion(usage: dict[str, Any] | None) -> dict[str, Any]:
    message = {"role": "assistant", "content": "ok"}
    return {"id": "1", "model": "m-2026", "choices": [{"index": 0, "message": message}], "usage": usage}


def test_the_reported_cost_comes_before_the_table(monkeypatch: pytest.MonkeyPatch) -> None:
    usage = {**TOKENS, "cost": 0.00123, "cost_details": {"upstream_inference_cost": None}}
    assert record(monkeypatch, completion(usage), **OPENROUTER) == {
        "model": "m",
        "prompt_tokens": 1000,
        "completion_tokens": 100,
        "cost": 0.00123,
    }


def test_a_reported_zero_is_free(monkeypatch: pytest.MonkeyPatch) -> None:
    assert record(monkeypatch, completion({**TOKENS, "cost": 0}), **OPENROUTER)["cost"] == 0


@pytest.mark.parametrize("usage", [TOKENS, {**TOKENS, "cost": None}, {**TOKENS, "cost": {"total": 1}}])
def test_without_a_reported_cost_the_table_counts(monkeypatch: pytest.MonkeyPatch, usage: dict[str, Any]) -> None:
    assert record(monkeypatch, completion(usage), **OPENAI)["cost"] == pytest.approx(0.003)


def test_a_model_missing_from_the_table_has_an_unknown_cost(monkeypatch: pytest.MonkeyPatch) -> None:
    unknown = record(monkeypatch, completion(TOKENS), prices={}, **OPENAI)
    assert unknown["cost"] is None and unknown["prompt_tokens"] == 1000


NO_COUNTS: list[dict[str, Any] | None] = [
    None,
    {},
    {"total_tokens": 1100},
    {"prompt_tokens": 1000},
    {"prompt_tokens": None, "completion_tokens": None},
    {"prompt_tokens": 0, "completion_tokens": 0},
]


@pytest.mark.parametrize("usage", NO_COUNTS)
def test_a_reply_without_token_counts_has_an_unknown_cost(
    monkeypatch: pytest.MonkeyPatch, usage: dict[str, Any] | None
) -> None:
    expected = {"model": "m", "prompt_tokens": None, "completion_tokens": None, "cost": None}
    assert record(monkeypatch, completion(usage), **OPENAI) == expected


def test_ollama_is_free_also_with_a_price(monkeypatch: pytest.MonkeyPatch) -> None:
    expected = {"model": "m", "prompt_tokens": 1000, "completion_tokens": 100, "cost": 0}
    assert record(monkeypatch, completion(TOKENS), provider="ollama") == expected


def test_anthropic_counts_cached_input_at_the_full_price(monkeypatch: pytest.MonkeyPatch) -> None:
    usage = {
        "input_tokens": 100,
        "cache_read_input_tokens": 700,
        "cache_creation_input_tokens": 200,
        "output_tokens": 100,
    }
    content = [{"type": "text", "text": "ok"}]
    head = {"id": "1", "type": "message", "role": "assistant", "model": "m-2026", "stop_reason": "end_turn"}
    recorded = record(monkeypatch, {**head, "content": content, "usage": usage}, provider="anthropic")
    assert recorded["prompt_tokens"] == 1000 and recorded["cost"] == pytest.approx(0.003)


@pytest.mark.parametrize("lifetime", [None, "ephemeral_5m_input_tokens", "ephemeral_1h_input_tokens"])
def test_cached_input_has_its_own_prices(monkeypatch: pytest.MonkeyPatch, lifetime: str | None) -> None:
    usage: dict[str, Any] = {
        "input_tokens": 100,
        "cache_read_input_tokens": 700,
        "cache_creation_input_tokens": 200,
        "output_tokens": 100,
    }
    if lifetime:
        usage["cache_creation"] = {lifetime: 200}
    head = {"id": "1", "type": "message", "role": "assistant", "model": "m-2026", "stop_reason": "end_turn"}
    answer = {**head, "content": [{"type": "text", "text": "ok"}], "usage": usage}
    prices = {"m": Price(input=2, output=10, cache_read=0, cache_write=3)}
    recorded = record(monkeypatch, answer, prices, provider="anthropic")
    assert recorded["cost"] == pytest.approx((100 * 2 + 200 * 3 + 100 * 10) / 1_000_000)


def test_prices_are_read_from_the_config_file(tmp_path: Path) -> None:
    path = tmp_path / "harness.toml"
    path.write_text('[prices."vendor/model-1.5"]\ninput = 1.5\noutput = 0\n')
    assert load_config(path, {}).prices == {"vendor/model-1.5": Price(input=1.5, output=0)}


@pytest.mark.parametrize(
    "table", ["input = -1\noutput = 1", "input = 1", "input = 1\noutput = inf", "input = 1\noutput = 1\ncached = 1"]
)
def test_wrong_prices_are_rejected(tmp_path: Path, table: str) -> None:
    path = tmp_path / "harness.toml"
    path.write_text(f'[prices."m"]\n{table}\n')
    with pytest.raises(ValidationError, match="prices"):
        load_config(path, {})


def review_session(tmp_path: Path, reviewer: ScriptedModel | None, script: list[AIMessage]) -> Any:
    tracer = Tracer(tmp_path / "run", secrets=[])
    config = Config(prices=PRICES, harness=HarnessConfig(parts=without("Guides", "CitationGuard")))
    task = TaskSpec(id="t", goal="answer the question", kind="research", acceptance=["an answer"])
    worker = ScriptedModel(script, name="m")
    result = run_session(
        task, Workspace(tmp_path), config, worker, reviewer=reviewer, runner=LocalRunner(), emit=tracer.emit
    )
    return result, read_trace(tracer.path)


def calls(records: list[dict[str, Any]]) -> list[tuple[str, str, float | None]]:
    return [(r["event"], r["call"]["model"], r["call"]["cost"]) for r in records if r.get("call")]


APPROVE = say('{"verdict": "approve"}')


def test_the_reviewers_call_is_recorded_under_its_own_model(tmp_path: Path) -> None:
    reviewer = ScriptedModel([used(APPROVE, 500_000, 0)], name="judge")
    result, records = review_session(tmp_path, reviewer, [used(say("done"), 1_000_000, 100_000)])
    assert calls(records) == [("model", "m", 3.0), ("review", "judge", 0.5)]
    assert result.steps == 1  # a review is not a step of the worker
    summary = summarize_trace(records)
    assert summary.line().startswith("2 model calls · 0 tool calls (0 failed) · 1600000 tokens · $3.5000 · ")


def test_a_reviewer_on_the_workers_model_is_recorded_once_too(tmp_path: Path) -> None:
    _, records = review_session(tmp_path, None, [used(say("done"), 1_000_000, 0), used(APPROVE, 500_000, 0)])
    assert calls(records) == [("model", "m", 2.0), ("review", "m", 1.0)]


def test_an_unreachable_reviewer_has_no_call_to_record(tmp_path: Path) -> None:
    reviewer = ScriptedModel([], name="judge")
    _, records = review_session(tmp_path, reviewer, [used(say("done"), 1, 0)] * 3)
    reviews = [r for r in records if r["event"] == "review"]
    assert len(reviews) == 2 and all(r["call"] is None for r in reviews)


def test_the_screeners_calls_count_toward_the_total_and_the_dollar_limit(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("one")
    tracer = Tracer(tmp_path / "run", secrets=[])
    config = Config(prices=PRICES, harness=HarnessConfig(parts=["Budget", "Screener"], max_dollars=1))
    task = TaskSpec(id="t", goal="look around in the workspace", acceptance=["an answer"])
    worker = ScriptedModel([used(call("read_file", path="a.txt"), 400_000), say("never asked")], name="m")
    screener = ScriptedModel([used(say('{"flagged": false}'), 200_000)], name="judge")
    spec = (task, Workspace(tmp_path), config, worker)
    result = run_session(*spec, screener=screener, runner=LocalRunner(), emit=tracer.emit)
    records = read_trace(tracer.path)
    assert calls(records) == [("model", "m", 0.8), ("screen", "judge", 0.2)]
    assert result.status == "max_dollars" and summarize_trace(records).cost == 1.0
    assert "screen: read_file clean · judge" in render_html(records, "t")


def test_a_screener_without_a_model_of_its_own_uses_the_workers(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("one")
    config = Config(harness=HarnessConfig(parts=["Budget", "Screener"]))
    task = TaskSpec(id="t", goal="look around in the workspace", acceptance=["an answer"])
    model = ScriptedModel([call("read_file", path="a.txt"), say('{"flagged": false}'), say("done")])
    result = run_session(task, Workspace(tmp_path), config, model, runner=LocalRunner())
    assert result.answer == "done" and "BEGIN " in model.calls[1][1]["content"]


def test_the_call_for_a_handoff_note_is_recorded(tmp_path: Path) -> None:
    tracer = Tracer(tmp_path / "run", secrets=[])
    script = [used(call("list_files"), 1_000_000, 0), used(say("note"), 1_000_000, 100_000)]
    config = Config(prices=PRICES, harness=HarnessConfig(parts=without("CheckGate", "Reviewer")))
    task = TaskSpec(id="t", goal="look around in the workspace", acceptance=["an answer"])
    model = ScriptedModel(script, name="m")
    run_session(task, Workspace(tmp_path), config, model, runner=LocalRunner(), emit=tracer.emit)
    assert calls(read_trace(tracer.path)) == [("model", "m", 2.0), ("reset", "m", 3.0)]


def model_event(cost: float | None, tokens: int | None = 10) -> dict[str, Any]:
    made = {"model": "m", "prompt_tokens": tokens, "completion_tokens": tokens, "cost": cost}
    return {"event": "model", "step": 1, "content": "", "elapsed_s": 1.0, "call": made}


@pytest.mark.parametrize(
    ("costs", "shown"),
    [
        ([0.25, 0.5], "$0.7500"),
        ([0.0], "$0.0000"),
        ([0.00001], "under $0.0001"),
        ([0.25, None], "$0.2500 + 1 calls of unknown cost"),
        ([None, None], "unknown cost"),
    ],
)
def test_the_total_says_when_costs_are_unknown(costs: list[float | None], shown: str) -> None:
    records = [model_event(cost) for cost in costs]
    assert shown in summarize_trace(records).parts()
    assert f"<span>{shown}</span>" in render_html(records, "t")


def test_the_html_names_model_tokens_and_cost_of_each_call() -> None:
    review = {**model_event(None, None), "event": "review", "verdict": "approve", "reasons": []}
    page = render_html([model_event(0.25), review], "t")
    assert "step 1 · model · m · 10+10 tokens · $0.2500" in page
    assert "review: approve · m · unknown tokens · unknown cost" in page


def test_a_trace_from_before_costs_still_renders() -> None:
    old = [
        {"event": "model", "step": 1, "content": "", "prompt_tokens": 7, "completion_tokens": 3, "elapsed_s": 1.0},
        {"event": "review", "verdict": "approve", "reasons": [], "elapsed_s": 2.0},
        {"event": "reset", "step": 1, "prompt_tokens": 7, "note": "n", "elapsed_s": 3.0},
    ]
    assert summarize_trace(old).line() == "1 model calls · 0 tool calls (0 failed) · 10 tokens · unknown cost · 3s"
    assert "step 1 · model · 7+3 tokens<" in render_html(old, "t")


def limited_job(tmp_path: Path, worker: ScriptedModel, reviewer: ScriptedModel, features: int = 1) -> tuple[Any, Any]:
    """A job with a limit of $1 per feature, and the reason each session stopped for."""
    job = Job(tmp_path)
    ids = ["one", "two"][:features]
    job.start([TaskSpec(id=i, goal=f"Create the file {i}.py", acceptance=["the file exists"]) for i in ids])
    config = Config(prices=PRICES, harness=HarnessConfig(parts=without("CheckGate"), max_dollars=1))
    stops: list[tuple[str, str]] = []

    def emit(event: str, data: dict[str, Any]) -> None:
        if event == "stop":
            stops.append((data["status"], data["reason"]))

    return run_job(job, config, worker, reviewer=reviewer, runner=LocalRunner(), emit=emit), stops


def write(name: str) -> AIMessage:
    return call("write_file", path=f"{name}.py", content="x = 1\n")


REJECT = say('{"verdict": "reject", "reasons": ["add a test"]}')


def test_the_reviewer_counts_toward_the_dollar_limit(tmp_path: Path) -> None:
    worker = ScriptedModel([used(write("one"), 1, 40_000), used(say("done"), 1, 40_000), say("never asked")], name="m")
    reviewer = ScriptedModel([used(REJECT, 200_000)], name="judge")  # $0.2 after the worker's $0.8
    summary, stops = limited_job(tmp_path, worker, reviewer)
    assert list(summary.left_for_person) == ["one"] and len(worker.calls) == 2
    assert stops == [("max_dollars", "dollar limit of $1 reached ($1.0000 spent)")]
    assert not (tmp_path / "one.py").exists()


def test_the_dollar_limit_covers_handoff_notes_and_every_session_of_a_feature(tmp_path: Path) -> None:
    worker = ScriptedModel(
        [used(write("one"), 200_000), used(say("note"), 300_000), say("never asked")], name="m"
    )  # $0.4 and a note of $0.6
    summary, stops = limited_job(tmp_path, worker, ScriptedModel([]))
    assert list(summary.left_for_person) == ["one"] and len(worker.calls) == 2
    assert [status for status, _ in stops] == ["reset", "max_dollars"]


def test_no_handoff_note_is_bought_once_the_dollar_limit_is_reached(tmp_path: Path) -> None:
    worker = ScriptedModel([used(write("one"), 500_000), say("never asked")], name="m")  # $1 and a full context
    summary, stops = limited_job(tmp_path, worker, ScriptedModel([]))
    assert list(summary.left_for_person) == ["one"] and len(worker.calls) == 1
    assert stops == [("max_dollars", "dollar limit of $1 reached ($1.0000 spent)")]


def test_no_handoff_note_is_bought_after_a_call_of_unknown_cost(tmp_path: Path) -> None:
    worker = ScriptedModel([used(write("one"), 500_000), say("never asked")], name="no price")
    summary, stops = limited_job(tmp_path, worker, ScriptedModel([]))
    assert list(summary.left_for_person) == ["one"] and len(worker.calls) == 1
    assert stops == [("max_dollars", "dollar limit of $1: a call has an unknown cost")]


def test_the_dollar_limit_covers_every_attempt_of_a_feature(tmp_path: Path) -> None:
    worker = ScriptedModel(
        [used(write("one"), 200_000), RuntimeError("a bug"), used(write("one"), 300_000), say("never asked")], name="m"
    )  # $0.4 and then $0.6
    summary, stops = limited_job(tmp_path, worker, ScriptedModel([]))
    assert list(summary.left_for_person) == ["one"] and len(worker.calls) == 3
    assert stops == [("max_dollars", "dollar limit of $1 reached ($1.0000 spent)")]


def test_every_feature_gets_the_whole_dollar_limit(tmp_path: Path) -> None:
    script = [used(m, 200, 45_000) for i in ("one", "two") for m in (write(i), say("done"))]  # $0.9 per feature
    reviewer = ScriptedModel([used(APPROVE, 1)] * 2, name="judge")
    summary, _ = limited_job(tmp_path, ScriptedModel(script, name="m"), reviewer, features=2)
    assert summary.passed == ["one", "two"]


def test_a_reviewer_of_unknown_cost_stops_a_feature_with_a_dollar_limit(tmp_path: Path) -> None:
    worker = ScriptedModel([used(write("one"), 200), used(say("done"), 200), say("never asked")], name="m")
    summary, stops = limited_job(tmp_path, worker, ScriptedModel([used(REJECT, 200)], name="no price"))
    assert list(summary.left_for_person) == ["one"] and len(worker.calls) == 2
    assert stops == [("max_dollars", "dollar limit of $1: a call has an unknown cost")]


def test_no_dollar_limit_by_default(tmp_path: Path) -> None:
    result, records = review_session(tmp_path, ScriptedModel([APPROVE]), [say(""), say("done")])
    assert result.ok and all(r["call"]["cost"] is None for r in records if r.get("call"))


@pytest.mark.parametrize("limit", ["0", "-1", "inf", "nan"])
def test_a_wrong_dollar_limit_is_rejected(tmp_path: Path, limit: str) -> None:
    path = tmp_path / "harness.toml"
    path.write_text(f"[harness]\nmax_dollars = {limit}\n")
    with pytest.raises(ValidationError, match="max_dollars"):
        load_config(path, {})
