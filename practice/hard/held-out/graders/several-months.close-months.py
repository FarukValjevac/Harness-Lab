from datetime import date

import pytest

from lumen.clock import Month
from lumen.closing import Cooperative, close_month, close_months
from tests.samples import BATTERY, member, quiet_month

MEMBERS = [member("ada", 2), member("bo", 1, joined=date(2026, 11, 20))]
MONTHS = [Month(2026, 11), Month(2026, 12), Month(2027, 1)]
READINGS = [
    reading
    for month in MONTHS
    for reading in quiet_month(
        MEMBERS,
        month,
        {("ada", month.days()[-1], 40): (1300, 0), ("bo", month.days()[-1], 90): (0, 777)},
    )
]


def test_it_is_like_one_by_one() -> None:
    start = coop = Cooperative(MEMBERS, BATTERY, 40, {"bo": 33})
    expected = []
    for month in MONTHS:
        expected.append(close_month(coop, month, READINGS))
        coop = expected[-1].next_start(coop)
    assert close_months(start, MONTHS[0], MONTHS[-1], iter(READINGS)) == expected
    assert len({closed.level for closed in expected}) == 3


def test_what_is_refused() -> None:
    coop = Cooperative(MEMBERS, BATTERY)
    with pytest.raises(ValueError, match="2026-11|2026-12"):
        close_months(coop, MONTHS[1], MONTHS[0], READINGS)
    with pytest.raises(ValueError, match="ada: no readings on 2027-02-01"):
        close_months(coop, MONTHS[2], Month(2027, 2), READINGS)
