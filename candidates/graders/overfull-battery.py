import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from lumen.closing import Cooperative
from tests.samples import BATTERY, member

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


@pytest.mark.parametrize("level", [-1, 10_001])
def test_impossible_levels_are_refused(level: int) -> None:
    with pytest.raises(ValueError, match="battery level must be 0 to 10000 Wh"):
        BATTERY.check_level(level)
    with pytest.raises(ValueError, match="battery level"):
        Cooperative([member("ada")], BATTERY, level)
    Cooperative([member("ada")], BATTERY, 10_000)


def test_the_battery_suite_notices_its_bug(tmp_path: Path) -> None:
    bug = """def check_level(self: Battery, level: WattHours) -> None:
    if level < 0:
        raise ValueError(f"the battery level must be 0 to {self.capacity} Wh, not {level}")


Battery.check_level = check_level
"""
    assert suite_notices(tmp_path, "test_battery.py", "battery", bug)
