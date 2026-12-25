import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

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


def test_the_bills_come_by_the_alphabet_whatever_the_file_says() -> None:
    members = [member("cleo", 2), member("b2", 2), member("ada"), member("bo", 2)]
    use = {("ada", date(2026, 3, 3), 48): (0, 100), ("cleo", date(2026, 3, 4), 48): (113, 0)}
    closed = [
        close_month(Cooperative(order, BATTERY), MARCH, quiet_month(order, MARCH, use))
        for order in (members, members[::-1], sorted(members, key=lambda m: m.id))
    ]
    assert [bill.member.id for bill in closed[0].bills] == ["ada", "b2", "bo", "cleo"]
    assert closed[0] == closed[1] == closed[2]


def test_the_members_suite_notices_its_bug(tmp_path: Path) -> None:
    bug = """def active_in(members: list[Member], month: Month) -> list[Member]:
    return [m for m in members if active_days(m, month)]
"""
    assert suite_notices(tmp_path, "test_members.py", "members", bug)
