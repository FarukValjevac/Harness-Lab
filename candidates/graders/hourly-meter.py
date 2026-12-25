import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from lumen.files import read_hourly_readings
from lumen.metering import Reading
from tests.samples import at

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


HEADER = "member,day,hour,produced_wh,used_wh\n"


def read(tmp_path: Path, rows: str) -> list[Reading]:
    path = tmp_path / "old.csv"
    path.write_text(HEADER + rows)
    return list(read_hourly_readings(path))


@pytest.mark.parametrize(
    ("day", "hour", "first"),
    [
        ("2026-03-03", "00:00", 0),
        ("2026-03-03", "23:00", 92),
        ("2026-03-29", "01:00", 4),
        ("2026-03-29", "03:00", 8),
        ("2026-03-29", "23:00", 88),
        ("2026-10-25", "02:00", 8),
        ("2026-10-25", "02:00b", 12),
        ("2026-10-25", "03:00", 16),
        ("2026-10-25", "23:00", 96),
    ],
)
def test_the_slots(tmp_path: Path, day: str, hour: str, first: int) -> None:
    when = date.fromisoformat(day)
    expected = [
        Reading("ada", at(when, first + i), p, u)
        for i, (p, u) in enumerate([(3, 1), (3, 1), (3, 0), (2, 0)])
    ]
    assert read(tmp_path, f"ada,{day},{hour},11,2\n") == expected


@pytest.mark.parametrize(
    "row",
    [
        "ada,2026-03-29,02:00,0,0",
        "ada,2026-03-03,02:00b,0,0",
        "ada,2026-10-25,03:00b,0,0",
        "ada,2026-03-03,24:00,0,0",
        "ada,2026-03-03,07:15,0,0",
        "ada,2026-03-03,07:00,-4,0",
        "ada,2026-03-03,07:00,0,-1",
        "ada,2026-03-03,07:00,0,1.5",
        "ada,2026-03-03,07:00,0",
        "ada,2026-03-29,02:00b,0,0",
    ],
)
def test_refused_rows(tmp_path: Path, row: str) -> None:
    with pytest.raises(ValueError, match="^old.csv line 3: "):
        read(tmp_path, f"ada,2026-03-03,00:00,0,0\n{row}\n")


def test_other_columns(tmp_path: Path) -> None:
    path = tmp_path / "old.csv"
    path.write_text("member,day,slot,produced_wh,used_wh\n")
    with pytest.raises(ValueError, match="must have the columns"):
        list(read_hourly_readings(path))


def test_the_file_is_described() -> None:
    assert "02:00b" in (ROOT / "docs/files.md").read_text()


LAST = """_right = read_hourly_readings


def read_hourly_readings(path: Path) -> Iterator[Reading]:
    hour: list[Reading] = []
    for reading in _right(path):
        hour.append(reading)
        if len(hour) == 4:
            for one, other in zip(hour, reversed(hour), strict=True):
                yield Reading(one.member, one.interval, other.produced, other.used)
            hour = []
"""
TWICE = """_right = read_hourly_readings


def read_hourly_readings(path: Path) -> Iterator[Reading]:
    for r in _right(path):
        slot = r.interval.slot
        second = r.interval.in_gift_hour
        yield Reading(r.member, Interval(r.interval.day, slot - 4 if second else slot), r.produced, r.used)
"""


@pytest.mark.parametrize("bug", [LAST, TWICE], ids=["last", "twice"])
def test_the_files_suite_notices(tmp_path: Path, bug: str) -> None:
    assert suite_notices(tmp_path, "test_files.py", "files", bug)
