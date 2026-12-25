import re
from datetime import date
from pathlib import Path

from lumen.billing import Line
from lumen.closing import ClosedMonth, Cooperative, close_month
from lumen.members import Member
from lumen.report import bill_text, statement_text
from tests.samples import BATTERY, MARCH, Use, member, quiet_month

ROOT = Path(__file__).parent.parent
PEAK = Line("peak")


def close(members: list[Member], use: Use) -> ClosedMonth:
    return close_month(Cooperative(members, BATTERY), MARCH, quiet_month(members, MARCH, use))


def peak(use: Use, who: Member | None = None) -> int:
    [bill] = close([who or member("ada")], use).bills
    return bill.energy[PEAK]


def used(*slots: tuple[int, int, int]) -> Use:
    return {("ada", date(2026, 3, day), slot): (0, wh) for day, slot, wh in slots}


def test_four_slots_in_a_row() -> None:
    assert peak(used((3, 10, 100), (3, 13, 200), (3, 14, 150), (3, 20, 340))) == 350
    assert peak(used((3, 10, 100), (3, 14, 200))) == 200
    assert peak({}) == 0


def test_over_midnight() -> None:
    assert peak(used((3, 94, 100), (3, 95, 100), (4, 0, 100), (4, 1, 100), (4, 2, 90))) == 400
    assert peak(used((29, 91, 100), (30, 0, 100))) == 200  # the short day ends with slot 91


def test_only_slots_on_active_days() -> None:
    bo = member("ada", joined=date(2026, 3, 3), left=date(2026, 3, 5))
    assert peak(used((3, 95, 900), (4, 0, 100), (5, 95, 70), (6, 0, 900)), bo) == 100


def test_only_what_is_bought_from_the_grid() -> None:
    members = [member("ada"), member("bo")]
    day = date(2026, 3, 3)
    closed = close(
        members,
        {("bo", day, 48): (2000, 0), ("ada", day, 48): (0, 1500), ("ada", day, 49): (0, 1000)},
    )
    ada, bo = closed.bills
    assert (ada.energy[PEAK], bo.energy[PEAK]) == (ada.energy[Line.GRID_BOUGHT], 0)


def test_rounding_and_the_cent_round() -> None:
    members = [member("ada", 1), member("bo", 3), member("cleo", 2)]
    use = {(id, date(2026, 3, 3), 0): (0, 80) for id in ("ada", "bo", "cleo")}
    closed = close(members, use)
    assert [bill.lines[PEAK] for bill in closed.bills] == [0, 1, 0]
    assert closed.statement.totals[PEAK] == 1


def test_the_grid_gets_it() -> None:
    closed = close([member("ada")], used((3, 0, 10_000)))
    assert closed.statement.grid == 290 + 50
    assert closed.statement.fund == 540
    assert (
        sum(bill.balance for bill in closed.bills) == closed.statement.grid + closed.statement.fund
    )


def test_the_text() -> None:
    closed = close([member("ada")], used((3, 0, 10_000)))
    rows = bill_text(closed.bills[0]).splitlines()
    assert rows[9:11] == [
        "peak              10.000 kWh        0.50",
        "fee                                 5.40",
    ]
    assert "peak                                0.50" in statement_text(
        closed.statement, "2026-03", 0
    )


def test_the_rulebook_is_right_everywhere() -> None:
    text = "".join(path.read_text() for path in sorted((ROOT / "docs").glob("*.md")))
    assert not re.search(r"eight\s+lines|All\s+eight", text)
    rules = (ROOT / "docs/rules-7-billing.md").read_text()
    [money] = re.findall(r"\*\*R7\.11\*\*(.*?)(?=\n- \*\*R|\n#|\Z)", rules, re.DOTALL)
    assert "peak" in money
