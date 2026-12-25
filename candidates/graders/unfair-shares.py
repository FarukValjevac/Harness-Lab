import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from lumen.battery import rights
from lumen.closing import Cooperative, close_month
from lumen.flows import Flow
from lumen.sharing import split_by_weight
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


@given(st.integers(0, 3000), st.lists(st.integers(1, 20), min_size=1, max_size=5))
def test_rights_go_by_beams(offer: int, beams: list[int]) -> None:
    members = [member(f"m{n}", count) for n, count in enumerate(beams)]
    assert rights(offer, members) == {m.id: offer * m.beams // sum(beams) for m in members}


def test_what_is_left_over_goes_to_the_largest_and_then_by_the_alphabet() -> None:
    assert split_by_weight(5, {"cleo": 7, "ada": 7, "bo": 7}) == {"ada": 2, "bo": 2, "cleo": 1}
    assert split_by_weight(4, {"ada": 5, "bo": 6, "cleo": 5}) == {"ada": 1, "bo": 2, "cleo": 1}


def test_a_month() -> None:
    members = [member("ada", 1), member("bo", 4)]
    use = {("bo", date(2026, 3, 3), 48): (0, 500), ("ada", date(2026, 3, 3), 48): (0, 500)}
    closed = close_month(
        Cooperative(members, BATTERY, 500), MARCH, quiet_month(members, MARCH, use)
    )
    taken = {
        id: sum(r.flows[id][Flow.BATTERY_TAKEN] for r in closed.settled) for id in ("ada", "bo")
    }
    assert taken == {"ada": 100, "bo": 400}


def test_the_battery_suite_notices_equal_rights(tmp_path: Path) -> None:
    bug = "def rights(offer: WattHours, active: Sequence[Member]) -> dict[str, WattHours]:\n    return {m.id: offer // len(active) for m in active}\n"
    assert suite_notices(tmp_path, "test_battery.py", "battery", bug)


def test_the_sharing_suite_notices_a_wrong_order(tmp_path: Path) -> None:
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
