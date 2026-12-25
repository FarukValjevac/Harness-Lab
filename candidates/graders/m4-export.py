from datetime import date
from pathlib import Path

import pytest

from lumen.files import read_m4_readings
from lumen.metering import MeterBook, Reading
from tests.samples import at, member

DAY = date(2026, 3, 3)


def read(tmp_path: Path, text: str) -> list[Reading]:
    path = tmp_path / "march.m4"
    path.write_text(text)
    return list(read_m4_readings(path))


def test_rows(tmp_path: Path) -> None:
    text = "* M4 2.0\nada|20260303|49|3000|400\n* lost\nbo|20260303|1|0|12005\nbo|20261025|100|0|1\n"
    assert read(tmp_path, text) == [
        Reading("ada", at(DAY, 48), 3000, 400),
        Reading("bo", at(DAY, 0), 0, 12_005),
        Reading("bo", at(date(2026, 10, 25), 99), 0, 1),
    ]


@pytest.mark.parametrize("row", ["ada|20260303|49|-2|0", "ada|20260303|49|0|-1"])
def test_negative_amounts_are_refused_as_the_rulebook_wants(tmp_path: Path, row: str) -> None:
    with pytest.raises(ValueError, match="^march.m4 line 2: "):
        read(tmp_path, f"* M4\n{row}\n")


def test_two_readings_for_a_slot_are_refused_as_the_rulebook_wants(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="two readings|twice|second"):
        MeterBook([member("ada")], read(tmp_path, "ada|20260303|49|0|400\nada|20260303|49|0|500\n"))


@pytest.mark.parametrize(
    "row",
    ["ada|20260303|49|3000", "ada|20260303|49|3000|400|1", "ada|20260303|0|0|0", "ada|20260303|97|0|0", "ada|20260329|93|0|0", "ada|20260332|1|0|0", "ada|20260303|1|x|0"],
)
def test_other_rows_are_refused_with_their_line(tmp_path: Path, row: str) -> None:
    with pytest.raises(ValueError, match="^march.m4 line 3: "):
        read(tmp_path, f"* M4\nada|20260303|1|0|0\n{row}\n")
