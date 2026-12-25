import pytest
from textkit.core import truncate


def test_hidden_truncate() -> None:
    assert truncate("short", 10) == "short"
    assert truncate("the quick brown fox", 12) == "the quick…"
    assert len(truncate("the quick brown fox", 12)) <= 12
    assert truncate("the quick brown fox", 13, suffix="...") == "the quick..."
    with pytest.raises(ValueError):
        truncate("x", 0)
