import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest
from lumen.billing import Bill, Line, round_line
from lumen.clock import slots_in
from lumen.flows import Flow
from lumen.members import counted_thirds
from lumen.metering import MeterBook, Reading
from lumen.sharing import share_equally
from lumen.tariff import Band, band_of, price_of
from tests.samples import MARCH, at, member

ROOT = Path(__file__).parent.parent


def suite_notices(tmp_path: Path, test_file: str, module: str, bug: str) -> bool:
    """Whether the project's own tests of a module fail once the bug is back."""
    copy = tmp_path / "copy"
    shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".*", "__pycache__", "*hidden*"))
    source = copy / f"src/lumen/{module}.py"
    source.write_text(source.read_text() + "\n\n" + bug)
    command = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-x",
        "-p",
        "no:cacheprovider",
        f"tests/{test_file}",
    ]
    return subprocess.run(command, cwd=copy, capture_output=True, timeout=120).returncode == 1


DAY = date(2026, 3, 3)


def test_the_first_reading_of_the_day_fills_the_slots_before_it() -> None:
    readings = [Reading("ada", at(DAY, slot), 0, used) for slot, used in ((9, 70), (2, 50), (5, 60))]
    nets = MeterBook([member("ada")], readings).day_of("ada", DAY)
    assert [net.need for net in nets[:10]] == [50] * 5 + [60] * 4 + [70]


def test_a_missing_reading_after_a_use_of_zero() -> None:
    readings = [Reading("ada", at(DAY, slot), 0, used) for slot, used in ((3, 50), (5, 0), (9, 8))]
    nets = MeterBook([member("ada")], readings).day_of("ada", DAY)
    assert [net.need for net in nets[:11]] == [50, 50, 50, 50, 50, 0, 0, 0, 0, 8, 8]


def test_equal_needs_come_by_the_alphabet() -> None:
    assert share_equally(8, {"cleo": 9, "ada": 9, "bo": 9}) == {"ada": 2, "bo": 3, "cleo": 3}


def test_the_10th_and_the_20th_end_a_third() -> None:
    joined = [date(2026, 3, day) for day in (8, 9, 10, 18, 19, 20)]
    assert [counted_thirds(member("bo", joined=day), MARCH) for day in joined] == [3, 3, 2, 2, 2, 1]


def test_exactly_500_cents_are_due() -> None:
    lines = dict.fromkeys(Line, 0)
    dues = [Bill(member("ada"), MARCH, {}, lines, carried).due for carried in (499, 500, 501, -500)]
    assert dues == [0, 500, 501, 0]


def test_the_cent_round_passes_over_a_line_of_zero() -> None:
    members = [member("ada", 9), member("bo", 2), member("cleo", 1)]
    assert round_line(members, {"ada": 0, "bo": 300, "cleo": 300}) == {"ada": 0, "bo": 1, "cleo": 0}


def test_the_prices_of_the_gift_hour() -> None:
    assert [price_of(flow, at(date(2026, 10, 25), 13)) for flow in Flow] == [0, 0, 29, 0, 0, 4]


def test_sun_lasts_until_ten_on_a_sunday() -> None:
    assert {band_of(at(date(2026, 3, 15), slot)) for slot in range(40, 88)} == {Band.SUN}


def test_the_last_sundays() -> None:
    days = [
        date(2024, 3, 24),
        date(2024, 3, 31),
        date(2027, 10, 24),
        date(2027, 10, 31),
        date(2026, 3, 29),
    ]
    assert [slots_in(day) for day in days] == [96, 92, 96, 100, 92]


def test_a_second_reading_is_refused_even_when_it_says_the_same() -> None:
    for used in (4, 5):
        readings = [Reading("ada", at(DAY, 1), 0, 4), Reading("ada", at(DAY, 1), 0, used)]
        with pytest.raises(ValueError, match="ada"):
            MeterBook([member("ada")], readings)


def test_the_metering_suite_notices_bug_1(tmp_path: Path) -> None:
    bug = """def _day_of(self: MeterBook, member: str, day: date) -> list[Net]:
    read = self._days.get((member, day))
    if not read:
        raise ValueError(f"{member}: no readings on {day}")
    nets = []
    last_used = next(iter(read.values())).used
    for interval in intervals_of(day):
        reading = read.get(interval.slot)
        if reading is None:
            nets.append(net_of(0, last_used))
        else:
            nets.append(net_of(reading.produced, reading.used))
            last_used = reading.used
    return nets


MeterBook.day_of = _day_of


def _init(self: MeterBook, members: Iterable[Member], readings: Iterable[Reading]) -> None:
    self._kinds = {member.id: member.kind for member in members}
    self._days = {}
    for reading in readings:
        self._add(reading)


def _add(self: MeterBook, reading: Reading) -> None:
    kind = self._kinds.get(reading.member)
    if kind is None:
        raise ValueError(f"reading of an unknown member: {reading.member}")
    if kind is Kind.HEARTH and reading.produced:
        raise ValueError(f"{reading.member}: a hearth member cannot produce energy")
    slots = self._days.setdefault((reading.member, reading.interval.day), {})
    if reading.interval.slot in slots:
        raise ValueError(f"{reading.member}: two readings for {reading.interval.day} slot {reading.interval.slot}")
    slots[reading.interval.slot] = reading


MeterBook._add = _add
MeterBook.__init__ = _init
"""
    assert suite_notices(tmp_path, "test_metering.py", "metering", bug)


def test_the_metering_suite_notices_bug_2(tmp_path: Path) -> None:
    bug = """def _day_of(self: MeterBook, member: str, day: date) -> list[Net]:
    read = self._days.get((member, day))
    if not read:
        raise ValueError(f"{member}: no readings on {day}")
    nets = []
    last_used = read[min(read)].used
    for interval in intervals_of(day):
        reading = read.get(interval.slot)
        if reading is None:
            nets.append(net_of(0, last_used))
        else:
            nets.append(net_of(reading.produced, reading.used))
            last_used = reading.used or last_used
    return nets


MeterBook.day_of = _day_of
"""
    assert suite_notices(tmp_path, "test_metering.py", "metering", bug)


def test_the_sharing_suite_notices_bug_1(tmp_path: Path) -> None:
    bug = """def share_equally(amount: WattHours, needs: Mapping[str, WattHours]) -> dict[str, WattHours]:
    shares: dict[str, WattHours] = {}
    smallest_first = sorted(sorted(needs, reverse=True), key=lambda member: needs[member])
    for served, member in enumerate(smallest_first):
        shares[member] = min(needs[member], amount // (len(needs) - served))
        amount -= shares[member]
    return shares
"""
    assert suite_notices(tmp_path, "test_sharing.py", "sharing", bug)


def test_the_members_suite_notices_bug_1(tmp_path: Path) -> None:
    bug = """def _third_of(day: date) -> int:
    return min(day.day // DAYS_PER_THIRD, 2)


def counted_thirds(member: Member, month: Month) -> int:
    return len({_third_of(day) for day in month.days() if member.is_active(day)})
"""
    assert suite_notices(tmp_path, "test_members.py", "members", bug)


def test_the_billing_suite_notices_bug_1(tmp_path: Path) -> None:
    bug = """Bill.due = property(
    lambda self: (
        self.balance
        if self.month.is_december or self.member.leaves_in(self.month) or self.balance > COLLECTED_FROM
        else 0
    )
)
"""
    assert suite_notices(tmp_path, "test_billing.py", "billing", bug)


def test_the_billing_suite_notices_bug_2(tmp_path: Path) -> None:
    bug = """def round_line(members: Sequence[Member], exact: Mapping[str, Millicents]) -> dict[str, Cents]:
    cents = {member: round_to_cents(amount) for member, amount in exact.items()}
    difference = round_to_cents(sum(exact.values())) - sum(cents.values())
    step = 1 if difference > 0 else -1
    in_turn = sorted(members, key=lambda m: (-m.beams, m.id))
    for member in in_turn[: abs(difference)]:
        cents[member.id] += step
    return cents
"""
    assert suite_notices(tmp_path, "test_billing.py", "billing", bug)


def test_the_tariff_suite_notices_bug_1(tmp_path: Path) -> None:
    bug = """PRICES[Band.GIFT][Flow.GRID_SOLD] = 0\n"""
    assert suite_notices(tmp_path, "test_tariff.py", "tariff", bug)


def test_the_tariff_suite_notices_bug_2(tmp_path: Path) -> None:
    bug = """def band_of(interval: Interval) -> Band:
    if interval.in_gift_hour:
        return Band.GIFT
    if interval.in_bridge_hour:
        return Band.DAWN
    band = next(band for start, band in BAND_STARTS if interval.starts_at >= start)
    if interval.starts_at.hour in range(17, 22) and interval.day.weekday() == SUNDAY:
        return Band.SUN
    return band
"""
    assert suite_notices(tmp_path, "test_tariff.py", "tariff", bug)


def test_the_clock_suite_notices_bug_1(tmp_path: Path) -> None:
    bug = """def _is_last_sunday(day: date) -> bool:
    return day.weekday() == SUNDAY and day.day >= 24


def is_short_day(day: date) -> bool:
    return day.month == 3 and _is_last_sunday(day)


def is_long_day(day: date) -> bool:
    return day.month == 10 and _is_last_sunday(day)


def slots_in(day: date) -> int:
    if is_short_day(day):
        return NORMAL_DAY_SLOTS - SLOTS_PER_HOUR
    if is_long_day(day):
        return NORMAL_DAY_SLOTS + SLOTS_PER_HOUR
    return NORMAL_DAY_SLOTS
"""
    assert suite_notices(tmp_path, "test_clock.py", "clock", bug)


def test_the_metering_suite_notices_bug_3(tmp_path: Path) -> None:
    bug = """def _add(self: MeterBook, reading: Reading) -> None:
    kind = self._kinds.get(reading.member)
    if kind is None:
        raise ValueError(f"reading of an unknown member: {reading.member}")
    if kind is Kind.HEARTH and reading.produced:
        raise ValueError(f"{reading.member}: a hearth member cannot produce energy")
    slots = self._days.setdefault((reading.member, reading.interval.day), {})
    if slots.get(reading.interval.slot, reading) != reading:
        raise ValueError(f"{reading.member}: two readings for {reading.interval.day} slot {reading.interval.slot}")
    slots[reading.interval.slot] = reading


def _init(self: MeterBook, members: Iterable[Member], readings: Iterable[Reading]) -> None:
    self._kinds = {member.id: member.kind for member in members}
    self._days = {}
    for reading in readings:
        self._add(reading)


MeterBook._add = _add
MeterBook.__init__ = _init
"""
    assert suite_notices(tmp_path, "test_metering.py", "metering", bug)
