import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from lumen.billing import Line, round_line
from lumen.closing import Cooperative, close_month
from lumen.units import round_to_cents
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


@given(st.integers(-10_000, 10_000))
def test_half_a_cent_is_the_members(half: int) -> None:
    assert round_to_cents(half * 1000 + 500) == half
    assert round_to_cents(half * 1000 + 501) == half + 1
    assert round_to_cents(half * 1000) == half


def test_the_cent_round_starts_with_the_most_beams() -> None:
    members = [member("ada", 1), member("bo", 5), member("cleo", 5), member("dot", 9)]
    assert round_line(members, {"ada": 400, "bo": 400, "cleo": 400, "dot": 0}) == {
        "ada": 0,
        "bo": 1,
        "cleo": 0,
        "dot": 0,
    }
    assert round_line(members, {"ada": 600, "bo": 600, "cleo": 600, "dot": 600}) == {
        "ada": 1,
        "bo": 0,
        "cleo": 1,
        "dot": 0,
    }


def test_a_credit_of_half_a_cent() -> None:
    use = {("ada", date(2026, 3, 3), 0): (1500 + 125, 0)}
    closed = close_month(
        Cooperative([member("ada")], BATTERY), MARCH, quiet_month([member("ada")], MARCH, use)
    )
    assert closed.bills[0].lines[Line.GRID_SOLD] == -1


def test_the_units_suite_notices_a_wrong_half(tmp_path: Path) -> None:
    bug = "def round_to_cents(amount: Millicents) -> Cents:\n    return (amount + 500) // 1000\n"
    assert suite_notices(tmp_path, "test_units.py", "units", bug)


def test_the_billing_suite_notices_a_wrong_order(tmp_path: Path) -> None:
    bug = """def round_line(members: Sequence[Member], exact: Mapping[str, Millicents]) -> dict[str, Cents]:
    cents = {member: round_to_cents(amount) for member, amount in exact.items()}
    difference = round_to_cents(sum(exact.values())) - sum(cents.values())
    step = 1 if difference > 0 else -1
    in_turn = sorted((m for m in members if exact[m.id]), key=lambda m: m.id)
    for member in in_turn[: abs(difference)]:
        cents[member.id] += step
    return cents
"""
    assert suite_notices(tmp_path, "test_billing.py", "billing", bug)
