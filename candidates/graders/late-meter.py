import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from hypothesis import given
from hypothesis import strategies as st

from lumen.billing import Line
from lumen.clock import Interval, intervals_of
from lumen.closing import Cooperative, close_month
from lumen.metering import MeterBook, Net, Reading
from tests.samples import BATTERY, MARCH, at, member, quiet_month


ROOT = Path(__file__).parent.parent


def suite_notices(tmp_path: Path, test_file: str, module: str, bug: str) -> bool:
    """Whether the project's own tests of a module fail once the bug is back."""
    copy = tmp_path / "copy"
    shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".*", "__pycache__", "*hidden*"))
    source = copy / f"src/lumen/{module}.py"
    source.write_text(source.read_text() + "\n\n" + bug)
    command = [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", f"tests/{test_file}"]
    return subprocess.run(command, cwd=copy, capture_output=True, timeout=120).returncode == 1


def test_the_special_hours() -> None:
    short, long = date(2026, 3, 29), date(2026, 10, 25)
    assert [i.slot for i in intervals_of(short) if i.in_bridge_hour] == [8, 9, 10, 11]
    assert [i.slot for i in intervals_of(long) if i.in_gift_hour] == [12, 13, 14, 15]
    assert not any(i.in_bridge_hour or i.in_gift_hour for i in intervals_of(date(2026, 3, 22)))


@given(st.dictionaries(st.integers(0, 95), st.integers(0, 500), min_size=1))
def test_filling(used: dict[int, int]) -> None:
    day = date(2026, 3, 3)
    nets = MeterBook([member("ada")], [Reading("ada", Interval(day, slot), 0, wh) for slot, wh in used.items()]).day_of("ada", day)
    for slot, net in enumerate(nets):
        source = max((s for s in used if s <= slot), default=min(used))
        assert net == Net(need=used[source])


def test_the_bookkeepers_case() -> None:
    members = [member("bo")]
    readings = [r for r in quiet_month(members, MARCH, {("bo", date(2026, 3, 4), 95): (0, 900)}) if r.interval.day.day != 4 or r.interval.slot >= 48]
    [bill] = close_month(Cooperative(members, BATTERY), MARCH, readings).bills
    assert bill.energy[Line.GRID_BOUGHT] == 900


def test_the_clock_suite_notices_it(tmp_path: Path) -> None:
    bug = "Interval.in_bridge_hour = property(lambda self: is_short_day(self.day) and 0 <= self.slot - CHANGE_SLOT <= SLOTS_PER_HOUR)  # type: ignore\n"
    assert suite_notices(tmp_path, "test_clock.py", "clock", bug)


def test_the_metering_suite_notices_it(tmp_path: Path) -> None:
    bug = (
        "_right = MeterBook.day_of\n\n\n"
        "def _day_of(self: MeterBook, member: str, day: date) -> list[Net]:\n"
        "    read = self._days.get((member, day)) or {}\n"
        "    nets = _right(self, member, day)\n"
        "    return [net_of(0, read[max(read)].used) if slot < min(read) else net for slot, net in enumerate(nets)]\n\n\n"
        "MeterBook.day_of = _day_of\n"
    )
    assert suite_notices(tmp_path, "test_metering.py", "metering", bug)
