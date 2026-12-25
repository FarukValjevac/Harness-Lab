import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from lumen.clock import Month
from lumen.closing import Cooperative, close_month
from lumen.members import Kind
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
    ("kind", "balance", "due"),
    [
        (Kind.ROOF, 500, 500),
        (Kind.ROOF, 499, 0),
        (Kind.HEARTH, 300, 300),
        (Kind.HEARTH, 299, 0),
        (Kind.ROOF, -2000, -2000),
        (Kind.ROOF, -1999, 0),
        (Kind.HEARTH, -2000, -2000),
        (Kind.HEARTH, -1999, 0),
        (Kind.HEARTH, 499, 499),
        (Kind.ROOF, 0, 0),
    ],
)
def test_what_is_due(kind: Kind, balance: int, due: int) -> None:
    fees = {Kind.ROOF: 540, Kind.HEARTH: 360}
    coop = Cooperative([member("ada", 1, kind)], BATTERY, balances={"ada": balance - fees[kind]})
    [bill] = close_month(coop, MARCH, quiet_month([member("ada", 1, kind)], MARCH, {})).bills
    assert (bill.due, bill.carried_out) == (due, balance - due)


def test_december_and_the_last_month_stay_as_they_are() -> None:
    for who, month in (
        (member("ada"), Month(2026, 12)),
        (member("ada", left=date(2026, 3, 9)), MARCH),
    ):
        coop = Cooperative([who], BATTERY, balances={"ada": -600})
        [bill] = close_month(coop, month, quiet_month([who], month, {})).bills
        assert bill.carried_out == 0 and bill.due == bill.balance


def test_the_rulebook() -> None:
    rule = (ROOT / "docs/rules-7-billing.md").read_text().split("**R7.8**")[1].split("## ")[0]
    assert "300" in rule and "2000" in rule.replace(",", "").replace(" ", "").replace("\u202f", "")
    assert "credits included" not in rule


@pytest.mark.parametrize(
    ("roof", "hearth", "credit"),
    [
        (499, 300, 2000),
        (501, 300, 2000),
        (500, 299, 2000),
        (500, 301, 2000),
        (500, 300, 1999),
        (500, 300, 2001),
        (300, 500, 2000),
    ],
)
def test_the_billing_suite_notices(tmp_path: Path, roof: int, hearth: int, credit: int) -> None:
    bug = f"""def _due(self: Bill) -> Cents:
    least = {{"roof": {roof}, "hearth": {hearth}}}[self.member.kind.value]
    final = self.month.is_december or self.member.leaves_in(self.month)
    return self.balance if final or self.balance >= least or self.balance <= -{credit} else 0


Bill.due = property(_due)
"""
    assert suite_notices(tmp_path, "test_billing.py", "billing", bug)
