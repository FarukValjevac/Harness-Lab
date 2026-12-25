import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from lumen.battery import loss_of
from lumen.clock import Month
from lumen.sharing import split_by_weight
from tests.samples import MARCH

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


@given(st.integers(0, 5000))
def test_one_wh_is_lost_for_every_full_ten(accepted: int) -> None:
    assert loss_of(accepted) == accepted // 10


def test_what_is_left_over_goes_to_the_largest_and_then_by_the_alphabet() -> None:
    assert split_by_weight(5, {"cleo": 7, "ada": 7, "bo": 7}) == {"ada": 2, "bo": 2, "cleo": 1}
    assert split_by_weight(4, {"ada": 5, "bo": 6, "cleo": 5}) == {"ada": 1, "bo": 2, "cleo": 1}


@given(st.dates(date(2025, 1, 1), date(2028, 12, 31)))
def test_a_day_is_in_one_month(day: date) -> None:
    assert (day in MARCH) == (date(2026, 3, 1) <= day <= date(2026, 3, 31))
    assert day in Month(day.year, day.month)


def test_the_clock_suite_notices_its_bug(tmp_path: Path) -> None:
    bug = """Month.__contains__ = lambda self, day: day.month == self.number\n"""
    assert suite_notices(tmp_path, "test_clock.py", "clock", bug)


def test_the_battery_suite_notices_its_bug(tmp_path: Path) -> None:
    bug = """def loss_of(accepted: WattHours) -> WattHours:\n    return (accepted + 5) // 10\n"""
    assert suite_notices(tmp_path, "test_battery.py", "battery", bug)


def test_the_sharing_suite_notices_its_bug(tmp_path: Path) -> None:
    bug = """def split_by_weight(amount: WattHours, weights: Mapping[str, int]) -> dict[str, WattHours]:
    if amount == 0:
        return dict.fromkeys(weights, 0)
    total = sum(weights.values())
    shares = {member: amount * weight // total for member, weight in weights.items()}
    left_over = amount - sum(shares.values())
    heaviest_first = sorted(weights, key=lambda member: (weights[member], member), reverse=True)
    for member in heaviest_first[:left_over]:
        shares[member] += 1
    return shares
"""
    assert suite_notices(tmp_path, "test_sharing.py", "sharing", bug)
