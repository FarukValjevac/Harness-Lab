from datetime import date
from pathlib import Path

import pytest
from lumen.cli import main
from tests.samples import MARCH, member, quiet_month

ROOT = Path(__file__).parent.parent

COOP = """
[battery]
capacity_wh = 100
limit_wh = 10
level_wh = 0
[[members]]
id = "bo"
name = "Bo"
kind = "roof"
beams = 1
joined = 2026-03-28
[[members]]
id = "ada"
name = "Ada"
kind = "roof"
beams = 1
joined = 2024-01-01
left = 2026-03-03
"""


def files(tmp_path: Path, gone: set[tuple[str, date, int]]) -> list[str]:
    rows = "".join(
        f"{r.member},{r.interval.day},{r.interval.slot},0,0\n"
        for r in quiet_month([member("ada"), member("bo")], MARCH, {})
        if (r.member, r.interval.day, r.interval.slot) not in gone
    )
    (tmp_path / "coop.toml").write_text(COOP)
    (tmp_path / "readings.csv").write_text("member,day,slot,produced_wh,used_wh\n" + rows)
    return [str(tmp_path / "coop.toml"), str(tmp_path / "readings.csv")]


def test_gaps(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    gone = {("bo", date(2026, 3, 30), slot) for slot in range(96)}
    gone |= {("bo", date(2026, 3, 29), slot) for slot in (7, 8, 20)}
    gone |= {("ada", date(2026, 3, day), 95) for day in (3, 4)} | {("bo", date(2026, 3, 28), 1)}
    assert main(["gaps", *files(tmp_path, gone), "2026-03"]) == 0
    assert capsys.readouterr().out.replace("(1 slot)", "(1 slots)").splitlines() == [
        "ada 2026-03-03 23:45 to 24:00 (1 slots)",
        "bo 2026-03-29 01:45 to 03:15 (2 slots)",
        "bo 2026-03-29 06:00 to 06:15 (1 slots)",
        "bo 2026-03-30 00:00 to 24:00 (96 slots)",
    ]


def test_no_gaps(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["gaps", *files(tmp_path, {("ada", date(2026, 3, 4), 0)}), "2026-03"]) == 0
    assert capsys.readouterr().out == "no gaps\n"


def test_wrong_readings_are_still_a_problem(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    paths = files(tmp_path, set())
    with Path(paths[1]).open("a") as file:
        file.write("zoe,2026-03-03,0,0,0\n")
    assert main(["gaps", *paths, "2026-03"]) == 1
    assert "zoe" in capsys.readouterr().err


def test_the_command_is_documented() -> None:
    assert "lumen gaps" in (ROOT / "docs/files.md").read_text()
