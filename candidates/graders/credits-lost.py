import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from lumen.billing import Line
from lumen.clock import Month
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


@pytest.mark.parametrize(
    ("carried", "month", "due"),
    [
        (-1040, MARCH, 0),
        (-9000, MARCH, 0),
        (-1041, Month(2026, 12), -501),
        (-41, MARCH, 0),
        (-40, MARCH, 500),
    ],
)
def test_what_is_due(carried: int, month: Month, due: int) -> None:
    coop = Cooperative([member("ada")], BATTERY, balances={"ada": carried})
    [bill] = close_month(coop, month, quiet_month([member("ada")], month, {})).bills
    assert (bill.due, bill.carried_out) == (due, 540 + carried - due)


def test_a_statement_adds_up_all_bills() -> None:
    members = [member("ada"), member("bo", left=date(2026, 3, 31)), member("cleo")]
    use = {("bo", date(2026, 3, 3), 50): (90_000, 0), ("ada", date(2026, 3, 3), 50): (0, 5000)}
    coop = Cooperative(members, BATTERY, balances={"bo": -5000, "cleo": -800})
    closed = close_month(coop, MARCH, quiet_month(members, MARCH, use))
    assert closed.statement.totals == {
        line: sum(bill.lines[line] for bill in closed.bills) for line in Line
    }
    assert closed.statement.totals[Line.FEE] == 1620


def test_the_billing_suite_notices_credits_that_are_paid_early(tmp_path: Path) -> None:
    bug = """def _due(self: Bill) -> Cents:
    final = self.month.is_december or self.member.leaves_in(self.month)
    return self.balance if final or abs(self.balance) >= COLLECTED_FROM else 0


Bill.due = property(_due)
"""
    assert suite_notices(tmp_path, "test_billing.py", "billing", bug)


def test_the_statement_suite_notices_bills_left_out(tmp_path: Path) -> None:
    bug = """def state(bills: Sequence[Bill]) -> Statement:
    return Statement({line: sum(b.lines[line] for b in bills if b.due >= 0) for line in Line})
"""
    assert suite_notices(tmp_path, "test_statement.py", "statement", bug)
