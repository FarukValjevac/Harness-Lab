from datetime import date, time

import pytest

from lumen.clock import Interval, Month, intervals_of, slots_in

SHORT_DAY = date(2026, 3, 29)
LONG_DAY = date(2026, 10, 25)


@pytest.mark.parametrize(
    ("day", "slots"),
    [
        (date(2026, 3, 22), 96),
        (SHORT_DAY, 92),
        (date(2024, 3, 31), 92),
        (LONG_DAY, 100),
        (date(2027, 10, 31), 100),
        (date(2026, 10, 31), 96),
    ],
)
def test_only_the_last_sundays_of_march_and_october_differ(day: date, slots: int) -> None:
    """R1.4"""
    assert slots_in(day) == slots
    assert len(list(intervals_of(day))) == slots


@pytest.mark.parametrize(
    ("day", "slot", "clock"),
    [
        (date(2026, 3, 3), 0, time(0)),
        (date(2026, 3, 3), 95, time(23, 45)),
        (SHORT_DAY, 7, time(1, 45)),
        (SHORT_DAY, 8, time(3)),
        (SHORT_DAY, 91, time(23, 45)),
        (LONG_DAY, 11, time(2, 45)),
        (LONG_DAY, 12, time(2)),
        (LONG_DAY, 16, time(3)),
        (LONG_DAY, 99, time(23, 45)),
    ],
)
def test_clock_time_of_a_slot(day: date, slot: int, clock: time) -> None:
    """R1.5"""
    assert Interval(day, slot).starts_at == clock


@pytest.mark.parametrize(("day", "slot"), [(SHORT_DAY, 92), (LONG_DAY, 100), (LONG_DAY, -1)])
def test_a_slot_the_day_does_not_have_is_refused(day: date, slot: int) -> None:
    """R1.4"""
    with pytest.raises(ValueError, match="has no slot"):
        Interval(day, slot)


def test_the_special_hours_have_four_slots_on_one_day_each() -> None:
    """R1.6, R1.7"""
    days = [SHORT_DAY, LONG_DAY, date(2026, 10, 18)]
    intervals = [interval for day in days for interval in intervals_of(day)]
    bridge = [(i.day, i.slot) for i in intervals if i.in_bridge_hour]
    gift = [(i.day, i.slot) for i in intervals if i.in_gift_hour]
    assert bridge == [(SHORT_DAY, slot) for slot in (8, 9, 10, 11)]
    assert gift == [(LONG_DAY, slot) for slot in (12, 13, 14, 15)]


def test_a_month_has_all_its_days_in_order() -> None:
    """R1.8"""
    february = Month(2028, 2).days()
    assert (february[0], february[-1], len(february)) == (date(2028, 2, 1), date(2028, 2, 29), 29)


def test_month_is_read_and_written_as_year_and_number() -> None:
    assert str(Month.parse("2026-03")) == "2026-03"
    with pytest.raises(ValueError, match="not a month"):
        Month.parse("2026-13")
