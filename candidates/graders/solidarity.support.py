from collections.abc import Mapping
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from lumen.billing import Bill, Line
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


USE = {("ada", DAY, 48): (3000, 0), ("bo", DAY, 48): (0, 2000)}


def support(closed: ClosedMonth) -> list[int]:
    return [bill.lines[Line.SUPPORT] for bill in closed.bills]


def test_the_pot_is_split_by_thirds() -> None:
    members = [
        giver("ada", 50, 9),
        hearth("bo"),
        hearth("cleo", 5, date(2026, 3, 10)),
        hearth("dan", 1, date(2026, 3, 30)),
    ]
    closed = close(members, USE, pot=100)
    # thirds 3, 2 and 1: 50, 33 and 16, and the cent left over goes to bo
    assert support(closed) == [0, -51, -33, -16]
    assert closed.bills[0].lines[Line.SOLIDARITY] == closed.pot == 9
    assert closed.statement.solidarity == 9 - 100
    without = close(members, USE)
    assert (closed.statement.fund, closed.statement.grid) == (
        without.statement.fund,
        without.statement.grid,
    )
    assert support(without) == [0, 0, 0, 0] and without.pot == 9


def test_without_hearth_members_it_stays() -> None:
    members = [giver("ada", 50), member("eve"), hearth("bo", joined=date(2026, 3, 31))]
    use = {("ada", DAY, 48): (3000, 0), ("eve", DAY, 48): (0, 2000)}
    closed = close(members, use, pot=100)
    assert support(closed) == [0, 0] and closed.pot == 109


def test_the_line_and_the_field() -> None:
    assert list(Line)[-2:] == [Line.SOLIDARITY, Line.SUPPORT] and Line.SUPPORT.value == "support"
    bill: Bill = close([hearth("bo")], {}, pot=700).bills[0]
    assert Line.SUPPORT not in bill.energy
    assert bill.balance == 360 - 700
    assert Cooperative([], BATTERY, 0, {}, 5).pot == 5
    with pytest.raises(ValueError, match="pot"):
        Cooperative([], BATTERY, pot=-1)


def test_the_documents() -> None:
    root = Path(__file__).parent.parent
    assert "R7.13" in (root / "docs/rules-7-billing.md").read_text()
