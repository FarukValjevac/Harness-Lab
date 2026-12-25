from datetime import date
from itertools import pairwise

from hypothesis import given
from hypothesis import strategies as st
from lumen.clock import Interval, Stretch, stretches

DAY = date(2026, 3, 3)


@given(st.sets(st.integers(0, 95)))
def test_stretches(slots: set[int]) -> None:
    found = stretches(DAY, sorted(slots))
    covered = [slot for s in found for slot in range(s.first.slot, s.last.slot + 1)]
    assert covered == sorted(slots) and sum(s.length for s in found) == len(slots)
    assert all(b.first.slot - a.last.slot > 1 for a, b in pairwise(found))
    assert {i.day for s in found for i in (s.first, s.last)} <= {DAY}


def text(day: date, first: int, last: int) -> str:
    return str(Stretch(first=Interval(day, first), last=Interval(day, last)))


def test_the_text() -> None:
    spring, autumn = date(2026, 3, 29), date(2026, 10, 25)
    assert text(DAY, 48, 52) == "2026-03-03 12:00 to 13:15"
    assert text(DAY, 0, 95) == "2026-03-03 00:00 to 24:00"
    assert text(spring, 4, 7) == "2026-03-29 01:00 to 03:00"
    assert text(spring, 91, 91) == "2026-03-29 23:45 to 24:00"
    assert text(autumn, 8, 11) == "2026-10-25 02:00 to 02:00"
    assert text(autumn, 99, 99) == "2026-10-25 23:45 to 24:00"
