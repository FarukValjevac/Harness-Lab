import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from lumen.billing import Line
from lumen.clock import Month, intervals_of
from lumen.closing import Cooperative, close_month
from lumen.metering import MeterBook, Net, Reading
from lumen.tariff import Band, band_of
from tests.samples import BATTERY, at, member, quiet_month


ROOT = Path(__file__).parent.parent


def suite_notices(tmp_path: Path, test_file: str, module: str, bug: str) -> bool:
    """Whether the project's own tests of a module fail once the bug is back."""
    copy = tmp_path / "copy"
    shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".*", "__pycache__", "*hidden*"))
    source = copy / f"src/lumen/{module}.py"
    source.write_text(source.read_text() + "\n\n" + bug)
    command = [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", f"tests/{test_file}"]
    return subprocess.run(command, cwd=copy, capture_output=True, timeout=120).returncode == 1


DAY = date(2026, 10, 25)


@pytest.mark.parametrize("day", [DAY, date(2027, 10, 31), date(2026, 3, 29), date(2026, 10, 18), date(2026, 10, 24)])
def test_the_evening(day: date) -> None:
    evening = [band_of(i) for i in intervals_of(day) if 16 <= i.starts_at.hour < 22]
    assert set(evening) == {Band.DUSK if day.weekday() != 6 else Band.SUN} and len(evening) == 24


def test_a_use_of_zero_is_a_reading() -> None:
    read = [Reading("ada", at(DAY, slot), 0, used) for slot, used in ((1, 50), (3, 0), (6, 7))]
    nets = MeterBook([member("ada")], read).day_of("ada", DAY)
    assert nets[:8] == [Net(need=50)] * 3 + [Net()] * 3 + [Net(need=7)] * 2


def test_the_bill_of_a_late_sunday_evening() -> None:
    month = Month(2026, 10)
    use = {("ada", DAY, 90): (0, 10_000)}
    [bill] = close_month(Cooperative([member("ada")], BATTERY), month, quiet_month([member("ada")], month, use)).bills
    assert bill.lines[Line.GRID_BOUGHT] == 270


def test_the_metering_suite_notices_a_lost_zero(tmp_path: Path) -> None:
    bug = """def _day_of(self: MeterBook, member: str, day: date) -> list[Net]:
    read = self._days.get((member, day))
    if not read:
        raise ValueError(f"{member}: no readings on {day}")
    nets, last_used = [], read[min(read)].used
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


def test_the_tariff_suite_notices_a_dusk_on_the_long_sunday(tmp_path: Path) -> None:
    bug = """_right = band_of


def band_of(interval: Interval) -> Band:
    late = interval.day.weekday() == SUNDAY and 88 <= interval.slot < 92
    return Band.DUSK if late and _right(interval) is Band.SUN else _right(interval)
"""
    assert suite_notices(tmp_path, "test_tariff.py", "tariff", bug)
