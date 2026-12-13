import json
from pathlib import Path

import pytest

from harness import __version__
from harness.cli import main
from harness.config import Config
from harness.model import FakeModel, Reply, ToolCall, call, say


def test_help_runs(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "harness" in capsys.readouterr().out


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--version"])
    assert __version__ in capsys.readouterr().out


def ping_with(monkeypatch: pytest.MonkeyPatch, *replies: Reply) -> FakeModel:
    model = FakeModel(list(replies))
    monkeypatch.setattr("harness.cli.create_model", lambda _config: model)
    monkeypatch.setattr("harness.cli.load_config", Config)
    return model


def test_ping_passes_when_the_model_calls_the_tool(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ping_with(monkeypatch, say("OK"), call("add", a=2, b=3))
    assert main(["ping"]) == 0
    assert "tool calls: ✓" in capsys.readouterr().out


def test_ping_fails_when_the_model_answers_in_text(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ping_with(monkeypatch, say("OK"), say("2 + 3 = 5"))
    assert main(["ping"]) == 1
    err = capsys.readouterr().err
    assert "answered in text" in err and "2 + 3 = 5" in err


def test_ping_fails_on_unusable_tool_arguments(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = Reply(tool_calls=[ToolCall("c1", "add", {}, error="arguments are not valid JSON")])
    ping_with(monkeypatch, say("OK"), broken)
    assert main(["ping"]) == 1
    assert "unusable arguments" in capsys.readouterr().err


def test_trace_prints_summary_line_and_html_path(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run_dir = tmp_path / "run-1"
    run_dir.mkdir()
    records = [
        {"event": "model", "step": 1, "prompt_tokens": 100, "completion_tokens": 25, "elapsed_s": 1.0},
        {
            "event": "tool",
            "step": 1,
            "name": "list_files",
            "arguments": {},
            "ok": True,
            "output": "a.py",
            "elapsed_s": 1.5,
        },
        {
            "event": "tool",
            "step": 1,
            "name": "read_file",
            "arguments": {},
            "ok": False,
            "output": "missing",
            "elapsed_s": 2.0,
        },
        {"event": "model", "step": 2, "prompt_tokens": 150, "completion_tokens": 45, "elapsed_s": 8.4},
    ]
    trace_file = run_dir / "trace.jsonl"
    trace_file.write_text("\n".join(json.dumps(r) for r in records) + "\n")

    assert main(["trace", str(run_dir)]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines == [
        "2 model calls · 2 tool calls (1 failed) · 320 tokens · 8s",
        str(run_dir / "trace.html"),
    ]
    page = (run_dir / "trace.html").read_text()
    assert "<span>2 model calls</span>" in page
    assert "<span>2 tool calls (1 failed)</span>" in page
    assert "<span>320 tokens</span>" in page
    assert "<span>8s</span>" in page
