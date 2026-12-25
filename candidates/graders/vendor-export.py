from datetime import date
from pathlib import Path

import pytest

from lumen.files import read_m3_readings
from lumen.metering import MeterBook, Net, Reading, net_of
from tests.samples import at, member

DAY = date(2026, 3, 3)


def read(tmp_path: Path, text: str) -> list[Reading]:
    path = tmp_path / "march.m3"
    path.write_text(text)
    return list(read_m3_readings(path))


def test_rows(tmp_path: Path) -> None:
    text = "# M3 4.1\nM3;ada;2026-03-03T48;3.000;0.400\n# lost\nM3;bo;2026-03-03T7;0.000;12.005\n"
    assert read(tmp_path, text) == [
        Reading("ada", at(DAY, 48), 3000, 400),
        Reading("bo", at(DAY, 7), 0, 12_005),
    ]


@pytest.mark.parametrize(
    "row",
    [
        "M2;ada;2026-03-03T48;3.000;0.400",
        "M3;ada;2026-03-03T48;3.000",
        "M3;ada;2026-03-03T48;3.000;0.400;1",
        "M3;ada;2026-03-03;3.000;0.400",
        "M3;ada;2026-03-03T96;3.000;0.400",
        "M3;ada;2026-03-03T48;3.0;0.400",
        "M3;ada;2026-03-03T48;3,000;0.400",
        "M3;ada;2026-03-03T48;-1.000;0.400",
        "M3;ada;2026-03-03T48;3;0.400",
    ],
)
def test_other_rows_are_refused_with_their_line(tmp_path: Path, row: str) -> None:
    with pytest.raises(ValueError, match="^march.m3 line 3: "):
        read(tmp_path, f"# M3\nM3;ada;2026-03-03T1;3.000;0.400\n{row}\n")


def test_the_cooperatives_rules_stay() -> None:
    assert net_of(109, 100) == Net()
    assert net_of(110, 100) == Net(surplus=10)


def test_two_readings_for_a_slot_are_still_refused(tmp_path: Path) -> None:
    row = "M3;ada;2026-03-03T48;3.000;0.400\n"
    with pytest.raises(ValueError, match="two readings"):
        MeterBook([member("ada")], read(tmp_path, row + row))
    assert len(read(tmp_path, row + row)) == 2  # the rulebook decides (R3.2), not the reader
