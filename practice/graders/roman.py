import pytest
from textkit.core import to_roman


def test_hidden_to_roman() -> None:
    assert to_roman(1994) == "MCMXCIV"
    assert to_roman(4) == "IV"
    assert to_roman(3999) == "MMMCMXCIX"
    for bad in (0, 4000, -1):
        with pytest.raises(ValueError):
            to_roman(bad)
