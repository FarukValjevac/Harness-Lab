from datetime import date

import pytest

from lumen.closing import Cooperative, close_month
from tests.samples import BATTERY, MARCH, member, quiet_month


def test_the_order_of_members_and_readings_changes_nothing() -> None:
    members = [member("ada", 2), member("bo", 2), member("cleo", 1)]
    use = {
        ("ada", date(2026, 3, 3), 48): (3001, 0),
        ("bo", date(2026, 3, 3), 48): (3001, 0),
        ("cleo", date(2026, 3, 3), 48): (0, 333),
    }
    readings = quiet_month(members, MARCH, use)
    forwards = close_month(Cooperative(members, BATTERY), MARCH, readings)
    backwards = close_month(Cooperative(members[::-1], BATTERY), MARCH, readings[::-1])
    assert forwards == backwards


def test_the_battery_level_is_handed_to_the_next_month() -> None:
    """R5.1"""
    members = [member("ada")]
    use = {("ada", date(2026, 3, 31), 91): (1000, 0)}
    closed = close_month(Cooperative(members, BATTERY, 50), MARCH, quiet_month(members, MARCH, use))
    assert closed.level == 950


def test_a_month_before_anyone_is_active_has_no_bills() -> None:
    """R2.7"""
    closed = close_month(
        Cooperative([member("ada", joined=date(2026, 3, 31))], BATTERY, 70), MARCH, []
    )
    assert (closed.bills, closed.level, closed.statement.fund) == ([], 70, 0)


def test_impossible_cooperatives_are_refused() -> None:
    with pytest.raises(ValueError, match="same id"):
        Cooperative([member("ada"), member("ada")], BATTERY)
    with pytest.raises(ValueError, match="unknown member: bo"):
        Cooperative([member("ada")], BATTERY, balances={"bo": 1})
    with pytest.raises(ValueError, match="battery level"):
        Cooperative([], BATTERY, level=10_001)
