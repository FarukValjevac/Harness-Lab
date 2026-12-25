from datetime import date

import pytest

from lumen.closing import ClosedMonth, Cooperative, close_month
from lumen.report import bill_text, day_text, energy, money, statement_text
from tests.samples import BATTERY, MARCH, member, quiet_month


@pytest.fixture(scope="module")
def closed() -> ClosedMonth:
    members = [member("ada", 2)]
    use = {("ada", date(2026, 3, 29), 9): (0, 1200)}
    coop = Cooperative(members, BATTERY, 300, {"ada": -700})
    return close_month(coop, MARCH, quiet_month(members, MARCH, use))


def test_money_and_energy() -> None:
    assert [money(1205), money(-5), money(-1205)] == ["12.05", "-0.05", "-12.05"]
    assert energy(1050) == "1.050 kWh"


def test_bill(closed: ClosedMonth) -> None:
    assert bill_text(closed.bills[0]).splitlines() == [
        "Ada (ada), 2026-03",
        "----------------------------------------",
        "pool taken         0.000 kWh        0.00",
        "battery taken      0.300 kWh        0.07",
        "grid bought        0.900 kWh        0.31",
        "losses             0.000 kWh        0.00",
        "pool given         0.000 kWh        0.00",
        "battery given      0.000 kWh        0.00",
        "grid sold          0.000 kWh        0.00",
        "fee                                 6.30",
        "----------------------------------------",
        "carried from last month            -7.00",
        "due                                 0.00",
        "carried to next month              -0.32",
    ]


def test_statement(closed: ClosedMonth) -> None:
    text = statement_text(closed.statement, str(closed.month), closed.level)
    assert text.splitlines()[-3:] == [
        "to the grid                         0.31",
        "to the fund                         6.37",
        "battery at the end of the month: 0.000 kWh",
    ]


def test_day_shows_the_clock_time_and_band_of_each_slot(closed: ClosedMonth) -> None:
    rows = day_text([r for r in closed.settled if r.interval.day == date(2026, 3, 29)]).splitlines()
    assert len(rows) == 93
    assert rows[10].split() == ["9", "03:15", "dawn", "0", "300", "900", "0", "0", "0", "0", "0"]
