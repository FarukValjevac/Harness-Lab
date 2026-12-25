import pytest

from textkit.cli import main


def test_title_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["title", "hello world"]) == 0
    assert capsys.readouterr().out == "Hello World\n"


def test_unknown_command_shows_usage(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["shout", "x"]) == 2
    assert "usage" in capsys.readouterr().err
