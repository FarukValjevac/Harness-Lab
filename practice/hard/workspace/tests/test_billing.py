from collections.abc import Mapping
from datetime import date

import pytest

from lumen.billing import Bill, Line, round_line
from lumen.clock import Month
from lumen.closing import Cooperative, close_month
from lumen.members import Kind, Member
from tests.samples import BATTERY, MARCH, Use, member, quiet_month


def bills_of(
    members: list[Member],
    use: Use,
    month: Month = MARCH,
    level: int = 0,
    balances: Mapping[str, int] | None = None,
) -> dict[str, Bill]:
    coop = Cooperative(members, BATTERY, level, balances or {})
    closed = close_month(coop, month, quiet_month(members, month, use))
    return {bill.member.id: bill for bill in closed.bills}


def test_a_quiet_month_still_shows_all_eight_lines() -> None:
    """R7.1"""
    bill = bills_of([member("ada")], {})["ada"]
    assert [line.value for line in bill.lines] == [
        "pool taken",
        "battery taken",
        "grid bought",
        "losses",
        "pool given",
        "battery given",
        "grid sold",
        "fee",
    ]
    assert list(bill.lines.values()) == [0, 0, 0, 0, 0, 0, 0, 540]


def test_a_line_is_rounded_once_for_the_whole_month() -> None:
    """R7.2: 31 times 0.435 cents is 13.485; rounded per slot it would be 0."""
    use = {("ada", day, 0): (0, 15) for day in MARCH.days()}
    assert bills_of([member("ada")], use)["ada"].lines[Line.GRID_BOUGHT] == 13


def test_losses_are_paid_by_beam_days_and_not_by_use() -> None:
    """R5.7, R5.8, R7.3"""
    ada, bo = member("ada", 1), member("bo", 3, Kind.HEARTH, joined=date(2026, 3, 16))
    use = {("ada", date(2026, 3, d), 48): (1500, 0) for d in range(1, 5)}
    bills = bills_of([ada, bo], use)
    # 600 Wh lost; beam-days 31 and 3 x 15 = 45.
    assert [bills[m].energy[Line.LOSSES] for m in ("ada", "bo")] == [244, 356]
    assert [bills[m].lines[Line.LOSSES] for m in ("ada", "bo")] == [4, 5]
    assert bills["ada"].lines[Line.BATTERY_GIVEN] == -48


def test_the_fee_is_per_counted_third() -> None:
    """R2.8, R7.4"""
    late = member("ada", 2, joined=date(2026, 3, 10))
    assert bills_of([late], {})["ada"].lines[Line.FEE] == 420


def test_energy_in_the_gift_hour_is_free_but_the_grid_is_not() -> None:
    """R6.5"""
    october, day = Month(2026, 10), date(2026, 10, 25)
    members = [member("ada"), member("bo", kind=Kind.HEARTH)]
    use = {("ada", day, 12): (1000, 0), ("bo", day, 12): (0, 1000), ("bo", day, 13): (0, 1000)}
    lines = bills_of(members, use, october)["bo"].lines
    assert (lines[Line.POOL_TAKEN], lines[Line.GRID_BOUGHT]) == (0, 29)


@pytest.mark.parametrize(
    ("carried", "due", "carried_out"), [(-41, 0, 499), (-40, 500, 0), (-900, 0, -360), (0, 540, 0)]
)
def test_a_balance_below_500_cents_is_carried_over(
    carried: int, due: int, carried_out: int
) -> None:
    """R7.7, R7.8: the lines add up to 540."""
    bill = bills_of([member("ada")], {}, balances={"ada": carried})["ada"]
    assert (bill.due, bill.carried_out) == (due, carried_out)


@pytest.mark.parametrize("carried", [-900, -500])
def test_december_and_the_leaving_month_are_settled_in_full(carried: int) -> None:
    """R7.9"""
    december = bills_of([member("ada")], {}, Month(2026, 12), balances={"ada": carried})["ada"]
    leaving = member("ada", left=date(2026, 3, 31))
    last = bills_of([leaving], {}, balances={"ada": carried})["ada"]
    assert (december.due, december.carried_out) == (540 + carried, 0)
    assert (last.due, last.carried_out) == (540 + carried, 0)


def test_the_cent_round_adds_missing_cents_by_beams() -> None:
    """R7.6: 3 x 0.4 cents is 1.2, but each member's part rounds to 0."""
    members = [member("ada", 1), member("bo", 2), member("cleo", 2)]
    assert round_line(members, {"ada": 400, "bo": 400, "cleo": 400}) == {
        "ada": 0,
        "bo": 1,
        "cleo": 0,
    }


def test_the_cent_round_takes_cents_back_when_there_are_too_many() -> None:
    """R7.6: 4 x 0.6 cents is 2.4, but each member's part rounds to 1."""
    members = [member("ada", 1), member("bo", 2), member("cleo", 2), member("dot", 1)]
    exact = {"ada": 600, "bo": 600, "cleo": 600, "dot": 600}
    assert round_line(members, exact) == {"ada": 1, "bo": 0, "cleo": 0, "dot": 1}


def test_the_cent_round_leaves_out_members_whose_line_is_zero() -> None:
    """R7.6"""
    members = [member("ada", 20), member("bo", 1), member("cleo", 1)]
    assert round_line(members, {"ada": 0, "bo": 400, "cleo": 400}) == {"ada": 0, "bo": 1, "cleo": 0}
