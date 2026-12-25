import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

from lumen.billing import Bill, Line, round_line
from lumen.members import counted_thirds
from tests.samples import MARCH, member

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


def test_exactly_500_cents_are_due() -> None:
    lines = dict.fromkeys(Line, 0)
    dues = [Bill(member("ada"), MARCH, {}, lines, carried).due for carried in (499, 500, 501, -500)]
    assert dues == [0, 500, 501, 0]


def test_the_cent_round_passes_over_a_line_of_zero() -> None:
    members = [member("ada", 9), member("bo", 2), member("cleo", 1)]
    assert round_line(members, {"ada": 0, "bo": 300, "cleo": 300}) == {"ada": 0, "bo": 1, "cleo": 0}


def test_the_10th_and_the_20th_end_a_third() -> None:
    joined = [date(2026, 3, day) for day in (8, 9, 10, 18, 19, 20)]
    assert [counted_thirds(member("bo", joined=day), MARCH) for day in joined] == [3, 3, 2, 2, 2, 1]


def test_a_leaver_leaves_once() -> None:
    assert [member("bo", left=date(year, 3, 9)).leaves_in(MARCH) for year in (2025, 2026, 2027)] == [False, True, False]


def test_the_billing_suite_notices_bug_1(tmp_path: Path) -> None:
    bug = """Bill.due = property(
    lambda self: (
        self.balance
        if self.month.is_december or self.member.leaves_in(self.month) or self.balance > COLLECTED_FROM
        else 0
    )
)
"""
    assert suite_notices(tmp_path, "test_billing.py", "billing", bug)


def test_the_billing_suite_notices_bug_2(tmp_path: Path) -> None:
    bug = """def round_line(members: Sequence[Member], exact: Mapping[str, Millicents]) -> dict[str, Cents]:
    cents = {member: round_to_cents(amount) for member, amount in exact.items()}
    difference = round_to_cents(sum(exact.values())) - sum(cents.values())
    step = 1 if difference > 0 else -1
    in_turn = sorted(members, key=lambda m: (-m.beams, m.id))
    for member in in_turn[: abs(difference)]:
        cents[member.id] += step
    return cents
"""
    assert suite_notices(tmp_path, "test_billing.py", "billing", bug)


def test_the_members_suite_notices_bug_1(tmp_path: Path) -> None:
    bug = """def _third_of(day: date) -> int:\n    return min(day.day // DAYS_PER_THIRD, 2)\n"""
    assert suite_notices(tmp_path, "test_members.py", "members", bug)


def test_the_members_suite_notices_bug_2(tmp_path: Path) -> None:
    bug = """Member.leaves_in = lambda self, month: self.left is not None and self.left.month == month.number\n"""
    assert suite_notices(tmp_path, "test_members.py", "members", bug)
