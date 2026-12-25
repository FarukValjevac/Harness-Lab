import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from lumen.metering import MeterBook, Reading
from tests.samples import at, member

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
    readings = [
        Reading("ada", at(DAY, slot), 0, used) for slot, used in ((9, 70), (2, 50), (5, 60))
    ]
    nets = MeterBook([member("ada")], readings).day_of("ada", DAY)
    assert [net.need for net in nets[:10]] == [50] * 5 + [60] * 4 + [70]


def test_a_missing_reading_after_a_use_of_zero() -> None:
    readings = [Reading("ada", at(DAY, slot), 0, used) for slot, used in ((3, 50), (5, 0), (9, 8))]
    nets = MeterBook([member("ada")], readings).day_of("ada", DAY)
    assert [net.need for net in nets[:11]] == [50, 50, 50, 50, 50, 0, 0, 0, 0, 8, 8]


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


MeterBook._add = _add
"""
    assert suite_notices(tmp_path, "test_metering.py", "metering", bug)
