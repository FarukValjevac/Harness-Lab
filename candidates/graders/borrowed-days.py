import re
from datetime import date, timedelta
from pathlib import Path

import pytest

from lumen.clock import slots_in
from lumen.closing import Cooperative, close_month
from lumen.flows import Flow
from lumen.metering import MeterBook, Net, Reading
from tests.samples import BATTERY, MARCH, at, member, quiet_month

ROOT = Path(__file__).parent.parent
WEEK = timedelta(days=7)


def borrowed(day: date, left_out: tuple[int, ...] = ()) -> list[int]:
    """What each slot uses, when the week before used 100 plus its slot number."""
    before = day - WEEK
    readings = [
        Reading("ada", at(before, slot), 0, 100 + slot)
        for slot in range(slots_in(before))
        if slot not in left_out
    ]
    return [net.need - 100 for net in MeterBook([member("ada")], readings).day_of("ada", day)]


def test_a_normal_day() -> None:
    assert borrowed(date(2026, 3, 11)) == list(range(96))


def test_production_is_not_borrowed() -> None:
    readings = [Reading("ada", at(date(2026, 3, 4), slot), 900, 0) for slot in range(96)]
    assert MeterBook([member("ada")], readings).day_of("ada", date(2026, 3, 11)) == [Net()] * 96


def test_gaps_in_the_week_before_are_filled_first() -> None:
    assert borrowed(date(2026, 3, 11), left_out=(0, 1, 40, 41))[:3] == [2, 2, 2]
    assert borrowed(date(2026, 3, 11), left_out=(0, 1, 40, 41))[39:43] == [39, 39, 39, 42]


def test_the_short_day_borrows_by_the_clock() -> None:
    assert borrowed(date(2026, 3, 29)) == [*range(8), *range(12, 96)]


def test_the_week_after_the_short_day() -> None:
    assert borrowed(date(2026, 4, 5)) == [*range(8), 7, 7, 7, 7, *range(8, 92)]


def test_the_long_day_borrows_the_hour_twice() -> None:
    assert borrowed(date(2026, 10, 25)) == [*range(12), *range(8, 96)]


def test_the_week_after_the_long_day() -> None:
    assert borrowed(date(2026, 11, 1)) == [*range(12), *range(16, 100)]


def test_two_weeks_without_readings_are_refused() -> None:
    readings = [Reading("ada", at(date(2026, 3, 4), slot), 0, 5) for slot in range(96)]
    with pytest.raises(ValueError, match="^ada: .*2026-03-18"):
        MeterBook([member("ada")], readings).day_of("ada", date(2026, 3, 18))


def test_a_guest_day_is_not_borrowed_from() -> None:
    bo = member("bo", joined=date(2026, 3, 4))
    readings = [r for r in quiet_month([bo], MARCH, {}) if r.interval.day.day != 11]
    with pytest.raises(ValueError, match="^bo: .*2026-03-11"):
        close_month(Cooperative([bo], BATTERY), MARCH, readings)
    late = [r for r in quiet_month([bo], MARCH, {}) if r.interval.day.day != 12]
    assert close_month(Cooperative([bo], BATTERY), MARCH, late).bills


def test_a_whole_month(tmp_path: Path) -> None:
    ada = member("ada")
    use = {("ada", date(2026, 3, 3), 50): (0, 40), ("ada", date(2026, 2, 24), 50): (0, 3)}
    readings = [r for r in quiet_month([ada], MARCH, use) if r.interval.day.day not in (3, 10)]
    readings += [
        Reading("ada", at(date(2026, 3, 3), slot), 0, 40 if slot == 50 else 0) for slot in range(96)
    ]
    closed = close_month(Cooperative([ada], BATTERY), MARCH, readings)
    assert sum(r.total(Flow.GRID_BOUGHT) for r in closed.settled) == 80


def test_one_reading_is_enough_to_borrow_nothing() -> None:
    day = date(2026, 3, 11)
    readings = [Reading("ada", at(day - WEEK, slot), 0, 100) for slot in range(96)] + [
        Reading("ada", at(day, 90), 0, 1)
    ]
    assert MeterBook([member("ada")], readings).day_of("ada", day) == [Net(need=1)] * 96


def test_the_rulebook_says_it() -> None:
    text = (ROOT / "docs/rules-3-metering.md").read_text()
    [rule] = re.findall(r"\*\*R3\.4\*\*(.*?)(?=\n- \*\*R|\n#|\Z)", text, re.DOTALL)
    assert "week" in rule or re.search(r"\*\*R3\.7\*\*[^#]*week", text)
