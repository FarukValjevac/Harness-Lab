from datetime import date
from pathlib import Path

import pytest

from lumen.clock import intervals_of
from lumen.files import read_m5_readings
from lumen.metering import Reading

DAYS = [date(2026, 3, 3), date(2026, 3, 29), date(2026, 7, 1), date(2026, 10, 25), date(2026, 10, 26)]


def read(tmp_path: Path, text: str) -> list[Reading]:
    path = tmp_path / "year.m5"
    path.write_text(text)
    return list(read_m5_readings(path))


@pytest.mark.parametrize("day", DAYS)
def test_every_slot(tmp_path: Path, day: date) -> None:
    summer = {date(2026, 3, 29): range(8, 92), date(2026, 7, 1): range(96), date(2026, 10, 25): range(12)}.get(day, range(0))
    intervals = list(intervals_of(day))
    rows = [f"ada;{day};{i.starts_at:%H:%M};{'S' if i.slot in summer else 'W'};{i.slot};{2 * i.slot}\n" for i in intervals]
    assert read(tmp_path, "".join(rows)) == [Reading("ada", i, i.slot, 2 * i.slot) for i in intervals]


@pytest.mark.parametrize(
    "row",
    [
        "ada;2026-03-29;02:15;S;0;0",
        "ada;2026-03-29;02:15;W;0;0",
        "ada;2026-03-03;12:10;W;0;0",
        "ada;2026-03-03;24:00;W;0;0",
        "ada;2026-03-03;12:00;X;0;0",
        "ada;2026-03-03;12:00;W;0",
        "ada;2026-03-03;12:00;W;-1;0",
    ],
)
def test_other_rows_are_refused_with_their_line(tmp_path: Path, row: str) -> None:
    with pytest.raises(ValueError, match="^year.m5 line 2: "):
        read(tmp_path, f"ada;2026-03-03;00:00;W;0;0\n{row}\n")
