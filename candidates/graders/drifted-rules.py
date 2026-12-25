import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from lumen.battery import Battery
from lumen.flows import Flow
from lumen.metering import Net, net_of
from lumen.sharing import split_by_weight
from lumen.tariff import price_of
from tests.samples import MARCH, at, member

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


def test_every_price() -> None:
    prices = {
        0: (18, 21, 29, 14, 10, 4),
        30: (22, 25, 34, 17, 12, 6),
        50: (12, 19, 27, 9, 8, 3),
        70: (26, 24, 39, 21, 13, 7),
    }
    assert {
        slot: tuple(price_of(flow, at(DAY, slot)) for flow in Flow) for slot in prices
    } == prices


@given(st.integers(0, 3000), st.integers(0, 3000), st.integers(0, 3000))
def test_what_the_battery_accepts(surplus: int, limit: int, room: int) -> None:
    assert Battery(3000, limit).accepts(surplus, 3000 - room) == min(surplus, limit, room * 10 // 9)


def test_crumbs() -> None:
    assert [net_of(100 + left, 100) for left in (9, 10, 11)] == [
        Net(),
        Net(surplus=10),
        Net(surplus=11),
    ]


def test_what_is_left_over_goes_to_the_largest_and_then_by_the_alphabet() -> None:
    assert split_by_weight(5, {"cleo": 7, "ada": 7, "bo": 7}) == {"ada": 2, "bo": 2, "cleo": 1}
    assert split_by_weight(4, {"ada": 5, "bo": 6, "cleo": 5}) == {"ada": 1, "bo": 2, "cleo": 1}


def test_a_leaver_leaves_once() -> None:
    assert [
        member("bo", left=date(year, 3, 9)).leaves_in(MARCH) for year in (2025, 2026, 2027)
    ] == [False, True, False]


def test_the_tariff_suite_notices_its_bug(tmp_path: Path) -> None:
    bug = """PRICES[Band.DAWN][Flow.BATTERY_GIVEN] = 21\n"""
    assert suite_notices(tmp_path, "test_tariff.py", "tariff", bug)


def test_the_battery_suite_notices_its_bug(tmp_path: Path) -> None:
    bug = """Battery.accepts = lambda self, surplus, level: min(surplus, self.limit, (self.capacity - level) // 9 * 10)
"""
    assert suite_notices(tmp_path, "test_battery.py", "battery", bug)


def test_the_metering_suite_notices_its_bug(tmp_path: Path) -> None:
    bug = """def net_of(produced: WattHours, used: WattHours) -> Net:
    if produced < used:
        return Net(need=used - produced)
    surplus = produced - used
    return Net(surplus=surplus if surplus > CRUMB_LIMIT else 0)
"""
    assert suite_notices(tmp_path, "test_metering.py", "metering", bug)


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


def test_the_members_suite_notices_its_bug(tmp_path: Path) -> None:
    bug = """Member.leaves_in = lambda self, month: self.left is not None and self.left.month == month.number\n"""
    assert suite_notices(tmp_path, "test_members.py", "members", bug)
