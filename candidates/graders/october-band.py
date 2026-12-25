import shutil
import subprocess
import sys
from datetime import date, time, timedelta
from pathlib import Path

from lumen.clock import Interval, slots_in
from lumen.tariff import Band, band_of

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


def last_sunday(year: int, month: int) -> date:
    day = date(year, month, 31)
    return day - timedelta(days=(day.weekday() + 1) % 7)


def test_slots_of_every_day() -> None:
    day = date(2020, 1, 1)
    while day.year < 2050:
        special = {last_sunday(day.year, 3): 92, last_sunday(day.year, 10): 100}
        assert slots_in(day) == special.get(day, 96), day
        day += timedelta(days=1)


def test_bands_and_times_around_the_change() -> None:
    for year in range(2020, 2050):
        for sunday in (
            last_sunday(year, 3) - timedelta(days=7),
            last_sunday(year, 10) - timedelta(days=7),
        ):
            assert band_of(Interval(sunday, 8)) is Band.NIGHT
            assert band_of(Interval(sunday, 13)) is Band.NIGHT
            assert Interval(sunday, 95).starts_at == time(23, 45)
        assert band_of(Interval(last_sunday(year, 3), 11)) is Band.DAWN
        assert band_of(Interval(last_sunday(year, 10), 15)) is Band.GIFT


def test_the_clock_suite_notices_it(tmp_path: Path) -> None:
    bug = "def _is_last_sunday(day: date) -> bool:\n    return day.weekday() == SUNDAY and day.day >= 24\n"
    assert suite_notices(tmp_path, "test_clock.py", "clock", bug)
