from datetime import date

from lumen.billing import Line
from lumen.closing import Cooperative, close_month
from tests.samples import BATTERY, MARCH, member, quiet_month


def test_the_grid_gets_its_lines_and_the_fund_the_rest() -> None:
    """R7.10, R7.11"""
    members = [member("ada"), member("bo")]
    use = {
        ("ada", date(2026, 3, 3), 48): (9000, 0),
        ("bo", date(2026, 3, 3), 48): (0, 2000),
        ("bo", date(2026, 3, 3), 80): (0, 1000),
    }
    coop = Cooperative(members, BATTERY, balances={"bo": 10_000})
    closed = close_month(coop, MARCH, quiet_month(members, MARCH, use))
    totals = closed.statement.totals
    assert totals[Line.POOL_TAKEN] == 24
    assert totals[Line.BATTERY_TAKEN] == 16  # half of 1350 Wh at 24 cents
    assert totals[Line.GRID_BOUGHT] == 13
    assert totals[Line.LOSSES] == 2
    assert totals[Line.POOL_GIVEN] == -18
    assert totals[Line.BATTERY_GIVEN] == -12
    assert totals[Line.GRID_SOLD] == -17  # 16.5, in the member's favour
    assert totals[Line.FEE] == 1080
    assert closed.statement.grid == -4
    assert closed.statement.fund == 1092
