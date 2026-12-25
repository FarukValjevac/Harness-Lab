from datetime import date
from pathlib import Path

import pytest

from lumen.battery import Battery
from lumen.files import read_battery, read_members, read_readings
from lumen.members import Kind, Member
from lumen.metering import Reading
from tests.samples import at

COOPERATIVE = """\
[battery]
capacity_wh = 10000
limit_wh = 1500
level_wh = 500

[[members]]
id = "ada"
name = "Ada Quill"
kind = "roof"
beams = 3
joined = 2025-06-01
left = 2026-08-31
carried = -120

[[members]]
id = "bo"
name = "Bo Fenn"
kind = "hearth"
beams = 1
joined = 2025-07-01
"""
HEADER = "member,day,slot,produced_wh,used_wh\n"


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "input"


def test_reads_members_balances_and_battery(path: Path) -> None:
    path.write_text(COOPERATIVE)
    members, balances = read_members(path)
    assert members == [
        Member("ada", "Ada Quill", Kind.ROOF, 3, date(2025, 6, 1), date(2026, 8, 31)),
        Member("bo", "Bo Fenn", Kind.HEARTH, 1, date(2025, 7, 1)),
    ]
    assert balances == {"ada": -120}
    assert read_battery(path) == (Battery(10_000, 1_500), 500)


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("beams = 3", "ada: beams is missing"),
        ("joined = 2025-06-01", "ada: joined is missing"),
        ('id = "bo"', "member 2: id is missing"),
    ],
)
def test_a_missing_field_is_named_with_its_member(path: Path, line: str, message: str) -> None:
    path.write_text(COOPERATIVE.replace(line, "", 1))
    with pytest.raises(ValueError, match=message):
        read_members(path)


@pytest.mark.parametrize(
    ("line", "wrong", "message"),
    [
        ("joined = 2025-06-01", "joined = 2025-06-01T08:00:00", "ada: joined is missing or not"),
        ('kind = "roof"', 'kind = "tent"', "ada: kind must be roof or hearth, not 'tent'"),
        ("beams = 1", "beams = true", "bo: beams is missing or not of type int"),
        ("beams = 1", "beams = 99", "^bo: beams must be 1 to 20"),
    ],
)
def test_a_wrong_value_is_named_with_its_member(
    path: Path, line: str, wrong: str, message: str
) -> None:
    path.write_text(COOPERATIVE.replace(line, wrong, 1))
    with pytest.raises(ValueError, match=message):
        read_members(path)


def test_a_member_must_be_a_table(path: Path) -> None:
    path.write_text('members = ["ada"]')
    with pytest.raises(ValueError, match="member 1 is not a table"):
        read_members(path)


def test_reads_readings(path: Path) -> None:
    path.write_text(HEADER + "ada,2026-03-03,48,3000,400\n")
    assert list(read_readings(path)) == [Reading("ada", at(date(2026, 3, 3), 48), 3000, 400)]


@pytest.mark.parametrize(
    "row", ["ada,2026-03-29,92,0,0", "ada,2026-03-03,1,0.5,0", "ada,2026-03-03,1"]
)
def test_a_bad_row_is_named_by_its_line(path: Path, row: str) -> None:
    """R3.2"""
    path.write_text(f"{HEADER}ada,2026-03-03,0,0,0\n{row}\n")
    with pytest.raises(ValueError, match="line 3"):
        list(read_readings(path))


def test_other_columns_are_refused(path: Path) -> None:
    path.write_text("member,day\n")
    with pytest.raises(ValueError, match="must have the columns"):
        list(read_readings(path))


def test_a_stray_quote_that_swallows_the_file_is_an_error(path: Path) -> None:
    path.write_text(f'{HEADER}"ada,2026-03-03,0,0,0\n' + "ada,2026-03-03,1,0,0\n" * 7000)
    with pytest.raises(ValueError, match="field larger than field limit"):
        list(read_readings(path))
