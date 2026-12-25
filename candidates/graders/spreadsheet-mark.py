from pathlib import Path

import pytest

from lumen.files import read_readings
from lumen.metering import MeterBook
from tests.samples import member

HEAD = "member,day,slot,produced_wh,used_wh\n"
MARK = b"\xef\xbb\xbf"
GOOD = "ada,2026-03-03,48,3000,400\n"


def book(tmp_path: Path, text: str, mark: bytes = MARK) -> MeterBook:
    path = tmp_path / "readings.csv"
    path.write_bytes(mark + text.encode())
    return MeterBook([member("ada")], read_readings(path))


def test_the_mark_makes_no_difference(tmp_path: Path) -> None:
    path = tmp_path / "readings.csv"
    path.write_bytes(MARK + (HEAD + GOOD).encode())
    marked = list(read_readings(path))
    path.write_bytes((HEAD + GOOD).encode())
    assert marked == list(read_readings(path))
    assert marked[0].member == "ada"


@pytest.mark.parametrize("mark", [MARK, b""])
@pytest.mark.parametrize(
    "rows",
    [
        "zoe,2026-03-03,48,1,1\n",
        GOOD,
        "ada,2026-03-03,49,-1,0\n",
        "ada,2026-03-03,96,1,0\n",
        "ada,2026-03-03,49,x,0\n",
    ],
)
def test_wrong_rows_are_still_refused(tmp_path: Path, rows: str, mark: bytes) -> None:
    with pytest.raises(ValueError, match="."):
        book(tmp_path, HEAD + GOOD + rows, mark)


def test_other_columns_are_still_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="must have the columns"):
        book(tmp_path, "day,member,slot,produced_wh,used_wh\n")


def test_a_test_covers_the_mark() -> None:
    text = (Path(__file__).parent / "test_files.py").read_text().lower()
    assert "sig" in text or "ufeff" in text or "xef" in text
