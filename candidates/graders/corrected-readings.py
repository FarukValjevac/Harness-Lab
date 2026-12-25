import re
from datetime import date
from pathlib import Path

import pytest

from lumen.cli import main
from lumen.files import read_readings
from lumen.metering import MeterBook, Net
from lumen.members import Kind
from tests.samples import member

ROOT = Path(__file__).parent.parent
DAY = date(2026, 3, 3)


def nets(tmp_path: Path, *rows: str, head: str = ",note") -> list[Net]:
    path = tmp_path / "readings.csv"
    path.write_text(f"member,day,slot,produced_wh,used_wh{head}\n" + "".join(f"{row}\n" for row in rows))
    members = [member("ada"), member("bo", kind=Kind.HEARTH)]
    return MeterBook(members, read_readings(path)).day_of("ada", DAY)


FIRST, CORRECTION = "ada,2026-03-03,5,0,400,", "ada,2026-03-03,5,90,0,correction"


def test_the_order_of_the_rows_does_not_matter(tmp_path: Path) -> None:
    other = "ada,2026-03-03,9,0,7,"
    expected = nets(tmp_path, FIRST, other, CORRECTION)
    assert expected[5] == Net(surplus=90)
    assert expected[6] == Net()  # what is missing is filled from the corrected use
    assert nets(tmp_path, CORRECTION, other, FIRST) == expected
    assert nets(tmp_path, other, CORRECTION, FIRST) == expected


@pytest.mark.parametrize(
    "rows",
    [
        [CORRECTION],
        [CORRECTION, "ada,2026-03-03,6,0,400,"],
        [CORRECTION, "bo,2026-03-03,5,0,400,"],
        [FIRST, CORRECTION, CORRECTION],
        [CORRECTION, FIRST, "ada,2026-03-03,5,0,1,correction"],
        [CORRECTION, FIRST, FIRST],
        [FIRST, FIRST],
        [FIRST, "ada,2026-03-03,5,0,-1,correction"],
        [FIRST, "ada,2026-03-03,5,0,1,corrected"],
        [FIRST, "bo,2026-03-03,5,0,1,", "bo,2026-03-03,5,1,1,correction"],
    ],
)
def test_what_is_refused(tmp_path: Path, rows: list[str]) -> None:
    with pytest.raises(ValueError, match=r"2026-03-03|line \d|bo: a hearth"):
        nets(tmp_path, *rows)


def test_a_lonely_correction_is_named(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="ada") as error:
        nets(tmp_path, "ada,2026-03-03,6,0,400,", CORRECTION)
    assert "2026-03-03" in str(error.value) and str(error.value)[0].islower()


def test_five_columns_are_still_fine(tmp_path: Path) -> None:
    assert nets(tmp_path, "ada,2026-03-03,5,0,400", head="")[5] == Net(need=400)


def test_the_documents_know_corrections() -> None:
    assert "correction" in (ROOT / "docs/files.md").read_text()
    assert re.search("correction", (ROOT / "docs/rules-3-metering.md").read_text(), re.IGNORECASE)
