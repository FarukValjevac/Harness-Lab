import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from lumen.billing import Line
from lumen.clock import Month
from lumen.closing import Cooperative, close_month
from lumen.members import beam_days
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


@given(st.integers(2, 31), st.integers(1, 20))
def test_beam_days_end_with_the_last_active_day(day: int, beams: int) -> None:
    assert beam_days(member("bo", beams, left=date(2026, 3, day)), MARCH) == beams * day


@pytest.mark.parametrize(
    ("left", "month", "due"),
    [
        (date(2026, 3, 31), MARCH, 440),
        (date(2027, 3, 31), MARCH, 0),
        (date(2028, 3, 2), MARCH, 0),
        (date(2026, 4, 1), MARCH, 0),
        (date(2027, 1, 20), Month(2027, 1), 260),
    ],
)
def test_only_the_leaving_month_is_settled_in_full(left: date, month: Month, due: int) -> None:
    ada = member("ada", left=left)
    coop = Cooperative([ada], BATTERY, balances={"ada": -100})
    [bill] = close_month(coop, month, quiet_month([ada], month, {})).bills
    assert (bill.due, bill.carried_out) == (due, 440 - due if not due else 0)


def test_the_losses_of_a_month_with_a_leaver() -> None:
    members = [member("ada"), member("bo", 3, left=date(2026, 3, 10))]
    use = {("ada", date(2026, 3, 3), 48): (1500, 0)}
    closed = close_month(Cooperative(members, BATTERY), MARCH, quiet_month(members, MARCH, use))
    assert [bill.energy[Line.LOSSES] for bill in closed.bills] == [77, 73]


def test_the_members_suite_notices_wrong_beam_days(tmp_path: Path) -> None:
    bug = """def beam_days(member: Member, month: Month) -> int:
    return member.beams * sum(member.joined < d for d in month.days())
"""
    assert suite_notices(tmp_path, "test_members.py", "members", bug)


def test_the_members_suite_notices_a_wrong_leaving_month(tmp_path: Path) -> None:
    bug = "Member.leaves_in = lambda self, month: self.left is not None and self.left.month == month.number\n"
    assert suite_notices(tmp_path, "test_members.py", "members", bug)
