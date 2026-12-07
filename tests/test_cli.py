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
