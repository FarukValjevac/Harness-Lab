import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from lumen.metering import MeterBook, Net, Reading, net_of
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


@given(st.integers(0, 3000), st.integers(0, 3000))
def test_only_less_than_10_wh_is_a_crumb(produced: int, used: int) -> None:
    left = produced - used
    assert net_of(produced, used) == Net(surplus=left if left >= 10 else 0, need=max(-left, 0))


@given(st.dictionaries(st.integers(0, 95), st.integers(1, 500), min_size=1, max_size=6))
def test_missing_readings(used: dict[int, int]) -> None:
    book = MeterBook(
        [member("ada")], [Reading("ada", at(DAY, slot), 0, wh) for slot, wh in used.items()]
    )
    expected = [used[max((s for s in used if s <= slot), default=min(used))] for slot in range(96)]
    assert [net.need for net in book.day_of("ada", DAY)] == expected


def test_the_metering_suite_notices_a_silent_night(tmp_path: Path) -> None:
    bug = """def day_of(self: MeterBook, member: str, day: date) -> list[Net]:
    read = self._days.get((member, day))
    if not read:
        raise ValueError(f"{member}: no readings on {day}")
    nets, last_used = [], 0
    for interval in intervals_of(day):
        reading = read.get(interval.slot)
        if reading is None:
            nets.append(net_of(0, last_used))
        else:
            nets.append(net_of(reading.produced, reading.used))
            last_used = reading.used
    return nets


MeterBook.day_of = day_of
"""
    assert suite_notices(tmp_path, "test_metering.py", "metering", bug)


def test_the_metering_suite_notices_a_crumb_that_is_too_large(tmp_path: Path) -> None:
    bug = """def net_of(produced: WattHours, used: WattHours) -> Net:
    if produced < used:
        return Net(need=used - produced)
    surplus = produced - used
    return Net(surplus=surplus if surplus > CRUMB_LIMIT else 0)
"""
    assert suite_notices(tmp_path, "test_metering.py", "metering", bug)
