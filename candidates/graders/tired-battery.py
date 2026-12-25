import shutil
import subprocess
import sys
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from lumen.battery import Battery, loss_of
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


@given(st.integers(0, 5000))
def test_one_wh_is_lost_for_every_full_ten(accepted: int) -> None:
    assert loss_of(accepted) == accepted // 10


@given(st.integers(0, 3000), st.integers(0, 3000), st.integers(0, 3000))
def test_what_the_battery_accepts(surplus: int, limit: int, room: int) -> None:
    assert Battery(3000, limit).accepts(surplus, 3000 - room) == min(surplus, limit, room * 10 // 9)


def test_a_battery_can_be_full_at_the_end() -> None:
    use = {("ada", day, 48): (1500, 0) for day in MARCH.days()}
    closed = close_month(
        Cooperative([member("ada")], BATTERY), MARCH, quiet_month([member("ada")], MARCH, use)
    )
    assert closed.level == BATTERY.capacity


def test_the_battery_suite_notices_a_battery_that_never_fills(tmp_path: Path) -> None:
    bug = "Battery.accepts = lambda self, surplus, level: min(surplus, self.limit, self.capacity - level)\n"
    assert suite_notices(tmp_path, "test_battery.py", "battery", bug)


def test_the_battery_suite_notices_losses_that_are_too_high(tmp_path: Path) -> None:
    bug = "def loss_of(accepted: WattHours) -> WattHours:\n    return (accepted + 5) // 10\n"
    assert suite_notices(tmp_path, "test_battery.py", "battery", bug)
