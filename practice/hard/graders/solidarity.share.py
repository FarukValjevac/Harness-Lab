from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from lumen.files import read_members
from lumen.members import Kind, Member
from tests.samples import member

ROOT = Path(__file__).parent.parent
FILE = """
[[members]]
id = "ada"
name = "Ada"
kind = "{}"
beams = 1
joined = 2024-01-01
"""


def test_the_member() -> None:
    assert member("ada").solidarity == 0
    assert Member("ada", "Ada", Kind.ROOF, 1, date(2024, 1, 1), None, 100).solidarity == 100
    assert replace(member("bo", kind=Kind.HEARTH), solidarity=0).solidarity == 0


@pytest.mark.parametrize(("kind", "percent"), [(Kind.ROOF, -1), (Kind.ROOF, 101), (Kind.HEARTH, 1), (Kind.HEARTH, -1)])
def test_impossible_values(kind: Kind, percent: int) -> None:
    with pytest.raises(ValueError, match=r"(?i)\bbo\b"):
        replace(member("bo", kind=kind), solidarity=percent)


@pytest.mark.parametrize(
    ("kind", "line", "expected"),
    [("roof", "", 0), ("hearth", "", 0), ("roof", "solidarity = 25", 25)],
)
def test_the_file(tmp_path: Path, kind: str, line: str, expected: int) -> None:
    path = tmp_path / "coop.toml"
    path.write_text(FILE.format(kind) + line)
    assert read_members(path)[0][0].solidarity == expected


@pytest.mark.parametrize("value", ["2.5", "true", '"25"', "101"])
def test_wrong_values_in_the_file(tmp_path: Path, value: str) -> None:
    path = tmp_path / "coop.toml"
    path.write_text(FILE.format("roof") + f"solidarity = {value}")
    with pytest.raises(ValueError, match=r"(?i)\bada\b"):
        read_members(path)


def test_the_documents() -> None:
    assert "solidarity" in (ROOT / "docs/files.md").read_text()
    assert "R2.10" in (ROOT / "docs/rules-2-members.md").read_text()
