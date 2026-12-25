import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from lumen.billing import Line
from lumen.clock import Month
from lumen.closing import Cooperative, close_month
from lumen.members import Kind
from lumen.tariff import fee_per_third
from tests.samples import BATTERY, member, quiet_month


ROOT = Path(__file__).parent.parent


def suite_notices(tmp_path: Path, test_file: str, module: str, bug: str) -> bool:
    """Whether the project's own tests of a module fail once the bug is back."""
    copy = tmp_path / "copy"
    shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".*", "__pycache__", "*hidden*"))
    source = copy / f"src/lumen/{module}.py"
    source.write_text(source.read_text() + "\n\n" + bug)
    command = [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", f"tests/{test_file}"]
    return subprocess.run(command, cwd=copy, capture_output=True, timeout=120).returncode == 1


@pytest.mark.parametrize("number", range(1, 13))
def test_the_fee(number: int) -> None:
    month, winter = Month(2027, number), number in (12, 1, 2)
    for beams in range(1, 21):
        assert fee_per_third(Kind.ROOF, beams, month) == 150 + 30 * beams
        assert fee_per_third(Kind.HEARTH, beams, month) == 90 + 30 * (min(beams, 5) if winter else beams)


def test_the_bill() -> None:
    members = [member("bo", 9, Kind.HEARTH)]
    for month, fee in ((Month(2027, 2), 720), (Month(2027, 3), 1080)):
        [bill] = close_month(Cooperative(members, BATTERY), month, quiet_month(members, month, {})).bills
        assert bill.lines[Line.FEE] == fee


def test_the_rulebook() -> None:
    text = (ROOT / "docs/rules-6-tariff.md").read_text()
    fees = text.split("**R6.8**")[1]
    assert "December" in fees and "February" in fees


@pytest.mark.parametrize(
    ("months", "kinds", "most"),
    [
        ((1, 2), "hearth", 5),
        ((12, 2), "hearth", 5),
        ((12, 1), "hearth", 5),
        ((11, 12, 1, 2), "hearth", 5),
        ((12, 1, 2, 3), "hearth", 5),
        ((12, 1, 2), "hearth roof", 5),
        ((12, 1, 2), "hearth", 6),
        ((12, 1, 2), "hearth", 4),
    ],
)
def test_the_tariff_suite_notices(tmp_path: Path, months: tuple[int, ...], kinds: str, most: int) -> None:
    bug = f"""def fee_per_third(kind: Kind, beams: int, month: object) -> Cents:
    if getattr(month, "number") in {months} and kind.value in {kinds.split()}:
        beams = min(beams, {most})
    return BASE_FEE[kind] + BEAM_FEE * beams
"""
    assert suite_notices(tmp_path, "test_tariff.py", "tariff", bug)
