import pytest
from lumen.clock import Month


def test_following() -> None:
    assert [Month(2026, n).following for n in (1, 11, 12)] == [
        Month(2026, 2),
        Month(2026, 12),
        Month(2027, 1),
    ]


def test_until() -> None:
    months = Month(2025, 12).until(Month(2028, 2))
    assert len(months) == 27 and months == sorted(set(months))
    assert (months[0], months[1], months[-1]) == (Month(2025, 12), Month(2026, 1), Month(2028, 2))
    assert Month(2026, 3).until(Month(2026, 3)) == [Month(2026, 3)]


@pytest.mark.parametrize("last", [Month(2026, 2), Month(2025, 12)])
def test_an_earlier_last_month_is_refused(last: Month) -> None:
    with pytest.raises(ValueError, match=r"2026-03|" + str(last)):
        Month(2026, 3).until(last)
