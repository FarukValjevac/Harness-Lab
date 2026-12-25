import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

from lumen.billing import Line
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


def test_a_month_with_a_leaver_and_a_sale() -> None:
    members = [
        member("ada"),
        member("bo", left=date(2026, 3, 31)),
        member("cleo", left=date(2026, 3, 9)),
    ]
    use = {
        ("bo", date(2026, 3, 3), 50): (9000, 0),
        ("ada", date(2026, 3, 9), 80): (0, 3000),
        ("cleo", date(2026, 3, 9), 80): (0, 3000),
    }
    closed = close_month(Cooperative(members, BATTERY), MARCH, quiet_month(members, MARCH, use))
    statement = closed.statement
    assert statement.totals == {
        line: sum(bill.lines[line] for bill in closed.bills) for line in Line
    }
    assert statement.totals[Line.FEE] == 1260
    assert statement.grid == statement.totals[Line.GRID_BOUGHT] + statement.totals[Line.GRID_SOLD]
    assert statement.grid + statement.fund == sum(bill.balance for bill in closed.bills)


def test_the_statement_suite_notices_a_grid_without_its_sales(tmp_path: Path) -> None:
    assert suite_notices(
        tmp_path, "test_statement.py", "statement", "GRID_LINES = (Line.GRID_BOUGHT,)\n"
    )


def test_the_statement_suite_notices_leavers_left_out(tmp_path: Path) -> None:
    bug = """def state(bills: Sequence[Bill]) -> Statement:
    staying = [bill for bill in bills if not bill.member.leaves_in(bill.month)]
    return Statement({line: sum(bill.lines[line] for bill in staying) for line in Line})
"""
    assert suite_notices(tmp_path, "test_statement.py", "statement", bug)
