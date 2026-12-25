import pytest
from textkit.core import parse_duration


def test_hidden_parse_duration() -> None:
    assert parse_duration("1h30m") == 5400
    assert parse_duration("2m5s") == 125
    assert parse_duration("45s") == 45
    assert parse_duration("2h") == 7200
    for bad in ("", "10", "5x", "h1", "1m1h"):
        with pytest.raises(ValueError):
            parse_duration(bad)
