import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from lumen.clock import Month, slots_in
from lumen.closing import Cooperative, close_month
from tests.samples import BATTERY, MARCH, member, quiet_month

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


@pytest.mark.parametrize("year", range(2024, 2040))
def test_only_one_day_of_each_kind_a_year(year: int) -> None:
    days = [day for number in range(1, 13) for day in Month(year, number).days()]
    [short] = [day for day in days if slots_in(day) == 92]
    [long] = [day for day in days if slots_in(day) == 100]
    assert (short.month, long.month) == (3, 10)
    assert min(short.day, long.day) > 24
    assert short.weekday() == long.weekday() == 6


@pytest.mark.parametrize(
    ("left", "month", "due"),
    [
        (date(2027, 3, 31), MARCH, 0),
        (date(2026, 3, 31), MARCH, 440),
        (date(2027, 1, 5), Month(2026, 1), 0),
        (date(2027, 1, 5), Month(2027, 1), 80),
    ],
)
def test_a_leaver_is_settled_once(left: date, month: Month, due: int) -> None:
    ada = member("ada", left=left)
    coop = Cooperative([ada], BATTERY, balances={"ada": -100})
    [bill] = close_month(coop, month, quiet_month([ada], month, {})).bills
    assert bill.due == due


def test_the_clock_suite_notices_days_of_another_year(tmp_path: Path) -> None:
    bug = "Month.__contains__ = lambda self, day: day.month == self.number\n"
    assert suite_notices(tmp_path, "test_clock.py", "clock", bug)


def test_the_clock_suite_notices_a_second_last_sunday(tmp_path: Path) -> None:
    bug = "def _is_last_sunday(day: date) -> bool:\n    return day.weekday() == SUNDAY and day.day >= 24\n"
    assert suite_notices(tmp_path, "test_clock.py", "clock", bug)
