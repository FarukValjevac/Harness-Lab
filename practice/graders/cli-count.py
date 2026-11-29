import pytest
from textkit.cli import main


def test_hidden_count_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["count", "one two three"]) == 0
    assert capsys.readouterr().out == "3\n"
    main(["nope", "x"])
    assert "count" in capsys.readouterr().err
