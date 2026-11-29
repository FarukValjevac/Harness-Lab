import pytest
from textkit.core import chunk


def test_hidden_chunk() -> None:
    assert chunk([1, 2, 3, 4, 5], 2) == [[1, 2], [3, 4], [5]]
    assert chunk([], 3) == []
    assert chunk(["a"], 1) == [["a"]]
    with pytest.raises(ValueError):
        chunk([1], 0)
