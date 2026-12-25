from datetime import date

import pytest
from hypothesis import given
from hypothesis import strategies as st

from lumen.clock import slots_in
from lumen.metering import MeterBook, Reading
from tests.samples import at, member

DAYS = [date(2026, 3, 3), date(2026, 3, 29), date(2026, 10, 25)]


@given(st.sampled_from(DAYS), st.sets(st.integers(0, 91)))
def test_missing(day: date, read: set[int]) -> None:
    book = MeterBook(
        [member("ada"), member("bo")], [Reading("ada", at(day, slot), 0, 5) for slot in read]
    )
    assert book.missing("ada", day) == [slot for slot in range(slots_in(day)) if slot not in read]
    assert book.missing("bo", day) == list(range(slots_in(day)))


def test_asking_changes_nothing() -> None:
    book = MeterBook([member("ada")], [])
    book.missing("ada", DAYS[0])
    with pytest.raises(ValueError, match="ada: no readings on 2026-03-03"):
        book.day_of("ada", DAYS[0])
