import shutil
import subprocess
import sys
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

from lumen.battery import Battery, loss_of
from lumen.metering import Net
from lumen.settlement import settle_interval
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


@given(st.integers(0, 3000), st.integers(0, 5000), st.integers(0, 3000), st.data())
def test_level_and_accounts(capacity: int, surplus: int, limit: int, data: st.DataObject) -> None:
    level = data.draw(st.integers(0, capacity))
    battery = Battery(capacity, limit)
    ada = member("ada")
    result = settle_interval(
        at(MARCH.days()[0]), [ada], {"ada": Net(surplus=surplus)}, battery, level
    )
    assert 0 <= result.level_after <= capacity
    assert sum(result.accounts().values()) == 0
    accepted = min(surplus, limit, (capacity - level) * 10 // 9)
    assert battery.accepts(surplus, level) == accepted
    assert result.lost == accepted // 10


@given(st.integers(0, 10_000))
@example(19)
def test_losses(accepted: int) -> None:
    assert loss_of(accepted) == accepted // 10


def test_the_battery_suite_notices_too_much_energy(tmp_path: Path) -> None:
    bug = (
        "def _accepts(self: Battery, surplus: WattHours, level: WattHours) -> WattHours:\n"
        "    return min(surplus, self.limit, -((level - self.capacity) * 10 // 9))\n\n\n"
        "Battery.accepts = _accepts\n"
    )
    assert suite_notices(tmp_path, "test_battery.py", "battery", bug)


def test_the_battery_suite_notices_a_wrong_loss(tmp_path: Path) -> None:
    bug = "def loss_of(accepted: WattHours) -> WattHours:\n    return (accepted + 1) // 10\n"
    assert suite_notices(tmp_path, "test_battery.py", "battery", bug)
