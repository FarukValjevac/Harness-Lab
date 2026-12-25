from pathlib import Path

import httpx
import pytest
from scripted import ScriptedModel, call, say

from harness.agent import run_agent
from harness.cli import main
from harness.config import Config, ModelConfig
from harness.langfuse import connect
from harness.tools.files import Workspace, file_tools
from harness.trace import (
    Tracer,
    read_trace,
    redact,
    render_html,
    run_meta,
    secret_values,
    summarize_trace,
    write_html,
)


def test_trace_records_a_whole_run(tmp_path: Path) -> None:
    tracer = Tracer(tmp_path / "run", secrets=[])
    ws = Workspace(tmp_path)
    model = ScriptedModel([call("list_files"), call("read_file", path="missing.py"), say("done")])
    run_agent("look around", model=model, tools=file_tools(ws), system="sys", emit=tracer.emit)
    records = read_trace(tracer.path)
    assert [r["event"] for r in records] == ["start", "model", "tool", "model", "tool", "model", "stop"]
    assert records[0]["task"] == "look around" and records[0]["system"] == "sys"
    assert records[4]["ok"] is False and "no such file" in records[4]["output"]
    assert all("time" in r and "elapsed_s" in r for r in records)

    page = write_html(tracer.path).read_text()
    assert page.startswith("<!doctype html>") and "<script>document.querySelectorAll" in page
    assert "3 model calls" in page and "2 tool calls (1 failed)" in page and "stopped: <b>done</b>" in page


def test_secrets_never_reach_the_trace(tmp_path: Path) -> None:
    secrets = secret_values({"GITHUB_TOKEN": "s3cr3t-value", "HOME": "/Users/x", "API_KEY": "short"})
    assert secrets == ["s3cr3t-value"]
    tracer = Tracer(tmp_path, secrets=secrets)
    tracer.emit(
        "tool",
        {"output": "token s3cr3t-value and ghp_" + "a" * 30, "nested": ["sk-" + "b" * 24, "sk-proj-c_" + "c" * 18]},
    )
    text = tracer.path.read_text()
    assert "s3cr3t" not in text and "ghp_" not in text and "sk-" not in text
    assert redact({"a": [1, "x"]}, []) == {"a": [1, "x"]}


def test_a_key_is_removed_when_its_variable_has_space_around_it() -> None:
    secrets = secret_values({"API_KEY": " s3cr3t-value\r", "TOKEN": "short     "})
    assert secrets == ["s3cr3t-value"]


def test_a_trace_keeps_unusual_line_separators_in_text(tmp_path: Path) -> None:
    tracer = Tracer(tmp_path, secrets=[])
    text = "one\u2028two\x85three\r\nfour"
    tracer.emit("model", {"content": text})
    tracer.emit("stop", {})
    assert [r.get("content") for r in read_trace(tracer.path)] == [text, None]


def test_html_escapes_model_output() -> None:
    page = render_html([{"event": "model", "step": 1, "content": "<script>x</script>", "elapsed_s": 0}], "t")
    assert "<script>x" not in page and "&lt;script&gt;" in page


def test_html_filters_event_kinds_and_escapes_model_output() -> None:
    page = render_html(
        [
            {"event": "model", "step": 1, "content": "<script>x</script>", "elapsed_s": 0},
            {
                "event": "tool",
                "step": 1,
                "name": "read_file",
                "arguments": {},
                "ok": True,
                "output": "ok",
                "elapsed_s": 1,
            },
        ],
        "t",
    )

    assert 'data-filter="model"' in page and 'data-filter="tool"' in page
    assert 'data-filter="checks"' in page and 'data-filter="review"' in page and 'data-filter="rest"' in page
    assert "role='group' aria-label='Filter trace events'" in page
    assert 'class="ev " data-kind="model"' in page and 'class="ev ok" data-kind="tool"' in page
    assert "<script>x</script>" not in page and "&lt;script&gt;" in page
    assert "<script>document.querySelectorAll" in page and "row.hidden = !visible" in page


def test_html_shows_a_reviewer_passthrough_with_the_reviews() -> None:
    page = render_html([{"event": "review_passthrough", "elapsed_s": 0}], "t")
    assert 'class="ev warn" data-kind="review"' in page and "let through without approval" in page


def test_html_shows_a_crash_with_its_traceback() -> None:
    page = render_html([{"event": "crash", "error": "KeyError: <a>", "traceback": "File <b>", "elapsed_s": 0}], "t")
    assert "crashed: KeyError: &lt;a&gt;" in page and "File &lt;b&gt;" in page


def test_trace_starts_with_what_produced_the_run(tmp_path: Path) -> None:
    worker = ModelConfig(provider="openrouter", model="some/model")
    judge = ModelConfig(provider="anthropic", model="<judge>")
    meta = run_meta(Config(models={"worker": worker, "judge": judge}), "v001")
    tracer = Tracer(tmp_path, secrets=[], meta=meta)
    record = read_trace(tracer.path)[0]
    assert record["event"] == "run"
    assert record["provider"] == "openrouter" and record["model"] == "some/model"
    assert record["base_url"] == "https://openrouter.ai/api/v1" and record["harness"] == "v001"
    same = {"provider": "openrouter", "model": "some/model", "base_url": "https://openrouter.ai/api/v1"}
    other = {"provider": "anthropic", "model": "<judge>", "base_url": "https://api.anthropic.com/v1"}
    assert record["roles"] == {"worker": same, "reviewer": same, "improver": same, "judge": other, "screener": same}
    page = write_html(tracer.path).read_text()
    assert "run · openrouter · <b>some/model</b>" in page and "harness v001" in page
    assert "judge: anthropic · &lt;judge&gt; · https://api.anthropic.com/v1" in page


def test_html_shows_the_start_of_an_older_trace() -> None:
    old = {"event": "run", "provider": "ollama", "model": "m", "base_url": "http://x/v1", "harness": "1.0.0"}
    assert "http://x/v1 · harness 1.0.0" in render_html([{**old, "elapsed_s": 0}], "t")


def test_summarize_trace_matches_html_header() -> None:
    records = [
        {"event": "model", "step": 1, "prompt_tokens": 120, "completion_tokens": 30, "elapsed_s": 1.2},
        {
            "event": "tool",
            "step": 1,
            "name": "read_file",
            "arguments": {},
            "ok": True,
            "output": "ok",
            "elapsed_s": 2.0,
        },
        {
            "event": "tool",
            "step": 1,
            "name": "edit_file",
            "arguments": {},
            "ok": False,
            "output": "err",
            "elapsed_s": 3.4,
        },
        {"event": "model", "step": 2, "prompt_tokens": 200, "completion_tokens": 50, "elapsed_s": 12.4},
    ]
    summary = summarize_trace(records)
    assert summary.line() == "2 model calls · 2 tool calls (1 failed) · 400 tokens · unknown cost · 12s"
    page = render_html(records, "t", summary=summary)
    for part in summary.parts():
        assert f"<span>{part}</span>" in page


def test_without_langfuse_keys_nothing_is_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    sent: list[httpx.Request] = []
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda _, request: sent.append(request))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("harness.models.chat_model", lambda *_: ScriptedModel([say("done")]))
    (tmp_path / "ws").mkdir()
    (tmp_path / "harness.toml").write_text('[harness]\nparts = ["Budget"]\n')
    (tmp_path / "task.toml").write_text('id = "one"\ngoal = "Create a file"\nacceptance = ["it exists"]\n')
    assert main(["run", "ws", "--task", "task.toml"]) == 0
    assert connect() is None and not sent and capsys.readouterr().err == ""
    [trace] = tmp_path.glob("runs/*/trace.jsonl")
    assert [r["event"] for r in read_trace(trace)] == ["run", "feature", "start", "model", "stop"]
