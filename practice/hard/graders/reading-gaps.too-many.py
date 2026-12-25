import re
from datetime import date
from pathlib import Path

import pytest

from lumen.closing import ClosedMonth, Cooperative, close_month
from tests.samples import BATTERY, MARCH, member, quiet_month


def close(without: int, days: int) -> ClosedMonth:
    """A month in which bo is active on some days and has no reading for the first slots of each."""
    members = [member("ada"), member("bo", left=date(2026, 3, days))]
    readings = [
        r
        for r in quiet_month(members, MARCH, {})
        if r.member == "ada" or r.interval.slot >= without
    ]
    return close_month(Cooperative(members, BATTERY), MARCH, readings)


def test_the_limit() -> None:
    assert close(9, 5).bills[1].filled == 45
    with pytest.raises(ValueError) as refused:
        close(10, 5)
    for part in ("bo", "50", "480", "2026-03"):
        assert re.search(rf"\b{part}\b", str(refused.value)), part


def test_exactly_one_in_ten() -> None:
    members = [member("bo", left=date(2026, 3, 5))]
    readings = quiet_month(members, MARCH, {})
    few = [r for r in readings if r.interval.day.day != 2 or r.interval.slot < 48]
    assert close_month(Cooperative(members, BATTERY), MARCH, few).bills[0].filled == 48
    with pytest.raises(ValueError, match="49"):
        close_month(Cooperative(members, BATTERY), MARCH, few[1:])


def test_the_documents() -> None:
    root = Path(__file__).parent.parent
    assert re.search(r"\*\*R3\.7\*\*", (root / "docs/rules-3-metering.md").read_text())
