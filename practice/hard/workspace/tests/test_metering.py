from datetime import date

import pytest

from lumen.clock import slots_in
from lumen.members import Kind
from lumen.metering import MeterBook, Net, Reading, net_of
from tests.samples import at, member

DAY = date(2026, 3, 3)


def test_own_production_covers_own_use_first() -> None:
    """R3.5"""
    assert net_of(produced=300, used=120) == Net(surplus=180)
    assert net_of(produced=120, used=300) == Net(need=180)


def test_a_surplus_below_10_wh_is_a_crumb_but_a_need_is_not() -> None:
    """R3.6"""
    assert net_of(109, 100) == Net()
    assert net_of(110, 100) == Net(surplus=10)
    assert net_of(100, 101) == Net(need=1)


def test_a_missing_reading_uses_the_nearest_earlier_use_and_no_production() -> None:
    """R3.3"""
    book = MeterBook(
        [member("ada")], [Reading("ada", at(DAY, 2), 0, 50), Reading("ada", at(DAY, 5), 900, 70)]
    )
    nets = book.day_of("ada", DAY)
    assert len(nets) == 96
    assert nets[:7] == [
        Net(need=50),  # before the first reading: the nearest later one
        Net(need=50),
        Net(need=50),
        Net(need=50),
        Net(need=50),
        Net(surplus=830),
        Net(need=70),
    ]


def test_missing_readings_are_filled_for_the_slots_the_day_has() -> None:
    """R1.4, R3.3"""
    for day in (date(2026, 3, 29), date(2026, 10, 25)):
        book = MeterBook([member("ada")], [Reading("ada", at(day), 0, 5)])
        assert book.day_of("ada", day) == [Net(need=5)] * slots_in(day)


def test_a_day_without_any_reading_is_refused() -> None:
    """R3.4"""
    with pytest.raises(ValueError, match="ada: no readings on 2026-03-03"):
        MeterBook([member("ada")], []).day_of("ada", DAY)


def test_refused_readings() -> None:
    """R3.1, R3.2"""
    members = [member("ada"), member("bo", kind=Kind.HEARTH)]
    good = Reading("ada", at(DAY), 0, 0)
    with pytest.raises(ValueError, match="unknown member"):
        MeterBook(members, [Reading("zoe", at(DAY), 0, 0)])
    with pytest.raises(ValueError, match="two readings"):
        MeterBook(members, [good, good])
    with pytest.raises(ValueError, match="hearth"):
        MeterBook(members, [Reading("bo", at(DAY), 1, 0)])
    with pytest.raises(ValueError, match="negative"):
        Reading("ada", at(DAY), 0, -1)
