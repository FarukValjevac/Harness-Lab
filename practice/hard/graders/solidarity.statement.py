from collections.abc import Mapping
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from lumen.closing import ClosedMonth, Cooperative, close_month
from lumen.members import Kind, Member
from tests.samples import BATTERY, MARCH, member, quiet_month

DAY = date(2026, 3, 3)


def giver(name: str, percent: int, beams: int = 1) -> Member:
    return replace(member(name, beams), solidarity=percent)


def hearth(name: str, beams: int = 1, joined: date = date(2024, 1, 1)) -> Member:
    return member(name, beams, Kind.HEARTH, joined)


def close(
    members: list[Member], use: Mapping[tuple[str, date, int], tuple[int, int]], **more: int
) -> ClosedMonth:
    return close_month(
        Cooperative(members, BATTERY, **more), MARCH, quiet_month(members, MARCH, use)
    )


def test_the_money_adds_up() -> None:
    use = {("ada", DAY, 48): (3000, 0), ("bo", DAY, 48): (0, 2000), ("bo", DAY, 85): (0, 900)}
    with_it = close([giver("ada", 50), hearth("bo")], use).statement
    without = close([giver("ada", 0), hearth("bo")], use).statement
    assert with_it.solidarity == 9 and without.solidarity == 0
    assert (with_it.fund, with_it.grid) == (without.fund, without.grid)
    assert with_it.grid + with_it.fund + with_it.solidarity == sum(with_it.totals.values())


def test_the_text(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from lumen.cli import main

    (tmp_path / "coop.toml").write_text(
        "[battery]\ncapacity_wh = 10\nlimit_wh = 1\nlevel_wh = 0\n[[members]]\nid = 'ada'\nname = 'Ada'\nkind = 'roof'\n"
        "beams = 1\njoined = 2024-01-01\nsolidarity = 100\n[[members]]\nid = 'bo'\nname = 'Bo'\nkind = 'hearth'\nbeams = 1\njoined = 2024-01-01\n"
    )
    use = {("ada", DAY, 48): (30_000, 0), ("bo", DAY, 48): (0, 30_000)}
    rows = "".join(
        f"{r.member},{r.interval.day},{r.interval.slot},{r.produced},{r.used}\n"
        for r in quiet_month([member("ada"), hearth("bo")], MARCH, use)
    )
    (tmp_path / "readings.csv").write_text("member,day,slot,produced_wh,used_wh\n" + rows)
    assert (
        main(["statement", str(tmp_path / "coop.toml"), str(tmp_path / "readings.csv"), "2026-03"])
        == 0
    )
    lines = capsys.readouterr().out.splitlines()
    assert "to the solidarity pot               2.70" in lines
    assert lines[lines.index("to the solidarity pot               2.70") - 1].startswith(
        "to the fund"
    )
