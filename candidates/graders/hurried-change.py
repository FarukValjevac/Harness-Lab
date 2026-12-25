import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from lumen.billing import Line
from lumen.clock import Month
from lumen.closing import Cooperative, close_month
from lumen.metering import Net, net_of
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


@pytest.mark.parametrize(
    ("left", "month", "due"),
    [
        (date(2027, 3, 31), MARCH, 0),
        (date(2026, 3, 31), MARCH, 440),
        (date(2027, 1, 5), Month(2027, 1), 80),
    ],
)
def test_a_leaver_is_settled_once(left: date, month: Month, due: int) -> None:
    ada = member("ada", left=left)
    coop = Cooperative([ada], BATTERY, balances={"ada": -100})
    [bill] = close_month(coop, month, quiet_month([ada], month, {})).bills
    assert bill.due == due


def test_ten_watt_hours_are_no_crumb() -> None:
    assert [net_of(100 + left, 100) for left in (9, 10, 11)] == [
        Net(),
        Net(surplus=10),
        Net(surplus=11),
    ]


def test_the_grid_and_the_fund() -> None:
    members = [member("ada"), member("bo")]
    use = {("bo", date(2026, 3, 3), 50): (9000, 0), ("ada", date(2026, 3, 9), 80): (0, 3000)}
    closed = close_month(Cooperative(members, BATTERY), MARCH, quiet_month(members, MARCH, use))
    totals = closed.statement.totals
    assert closed.statement.grid == totals[Line.GRID_BOUGHT] + totals[Line.GRID_SOLD]
    assert closed.statement.grid + closed.statement.fund == sum(
        bill.balance for bill in closed.bills
    )


def test_the_statement_suite_notices_its_bug(tmp_path: Path) -> None:
    bug = """GRID_LINES = (Line.GRID_BOUGHT,)\n"""
    assert suite_notices(tmp_path, "test_statement.py", "statement", bug)


def test_the_members_suite_notices_its_bug(tmp_path: Path) -> None:
    bug = """Member.leaves_in = lambda self, month: self.left is not None and self.left.month == month.number\n"""
    assert suite_notices(tmp_path, "test_members.py", "members", bug)


def test_the_metering_suite_notices_its_bug(tmp_path: Path) -> None:
    bug = """def net_of(produced: WattHours, used: WattHours) -> Net:
    if produced < used:
        return Net(need=used - produced)
    surplus = produced - used
    return Net(surplus=surplus if surplus > CRUMB_LIMIT else 0)
"""
    assert suite_notices(tmp_path, "test_metering.py", "metering", bug)
