from collections.abc import Mapping
from dataclasses import replace
from datetime import date
from pathlib import Path

from lumen.billing import Line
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


def test_the_line() -> None:
    use = {("ada", DAY, 48): (3000, 0), ("eve", DAY, 48): (1000, 0), ("bo", DAY, 48): (0, 2000)}
    bills = {
        b.member.id: b for b in close([giver("ada", 33), member("eve"), hearth("bo")], use).bills
    }
    order = list(Line)
    assert (
        order.index(Line.SOLIDARITY) == order.index(Line.FEE) + 1
        and Line.SOLIDARITY.value == "solidarity"
    )
    # 1500 Wh at 9 cents: 13500 millicents, 33 percent are 4455
    assert [bills[m].lines[Line.SOLIDARITY] for m in ("ada", "bo", "eve")] == [4, 0, 0]
    assert Line.SOLIDARITY not in bills["ada"].energy and Line.FEE not in bills["ada"].energy
    assert bills["ada"].balance == sum(bills["ada"].lines.values())


def test_it_is_rounded_as_a_line() -> None:
    names = ["ada", "bea", "cis"]
    # 100 Wh each at 9 cents: 900 millicents, of which 70 percent are 630, together 1890: 2 cents, one less than 3 times 1
    use = {(name, DAY, 48): (100, 0) for name in names} | {("bo", DAY, 48): (0, 300)}
    members = [giver("ada", 70), giver("bea", 70, 2), giver("cis", 70, 3), hearth("bo")]
    lines = {b.member.id: b.lines[Line.SOLIDARITY] for b in close(members, use).bills}
    assert lines == {"ada": 1, "bea": 1, "cis": 0, "bo": 0}


def test_a_part_of_a_millicent_is_dropped() -> None:
    # 111 Wh at 9 cents in sun: 999 millicents; 50 percent are 499.5 and round to 0, not to 1.
    use = {("ada", DAY, 48): (111, 0), ("bo", DAY, 48): (0, 111)}
    assert [
        close([giver("ada", p), hearth("bo")], use).bills[0].lines[Line.SOLIDARITY]
        for p in (50, 51)
    ] == [0, 1]


def test_the_documents() -> None:
    root = Path(__file__).parent.parent
    assert "R7.12" in (root / "docs/rules-7-billing.md").read_text()
