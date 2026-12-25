"""docs/worked-example.md: its slots, bills and statement."""

from datetime import date

import pytest

from lumen.billing import Line
from lumen.closing import ClosedMonth, Cooperative, close_month
from lumen.flows import Flow
from lumen.members import Kind
from tests.samples import BATTERY, MARCH, member, quiet_month

A, B, C = (date(2026, 3, 3), 48), (date(2026, 3, 12), 76), (date(2026, 3, 15), 68)
D, E, F = (date(2026, 3, 29), 9), (date(2026, 3, 30), 40), (date(2026, 3, 31), 50)


@pytest.fixture(scope="module")
def closed() -> ClosedMonth:
    members = [
        member("ada", 3),
        member("bo", 1, Kind.HEARTH),
        member("cleo", 2, joined=date(2026, 3, 10)),
    ]
    use = {
        ("ada", *A): (3000, 400),
        ("bo", *A): (0, 687),
        ("cleo", *A): (0, 900),
        ("ada", *B): (0, 900),
        ("bo", *B): (0, 300),
        ("cleo", *B): (0, 1200),
        ("ada", *C): (0, 400),
        ("bo", *C): (0, 253),
        ("cleo", *C): (600, 95),
        ("bo", *D): (0, 1000),
        ("ada", *E): (0, 5),
        ("cleo", *E): (109, 100),
        ("ada", *F): (1000, 0),
        ("bo", *F): (0, 100),
        ("cleo", *F): (501, 0),
    }
    coop = Cooperative(members, BATTERY, 500, {"ada": -60, "bo": 150})
    return close_month(coop, MARCH, quiet_month(members, MARCH, use))


def test_settling_the_slots(closed: ClosedMonth) -> None:
    settled = {(r.interval.day, r.interval.slot): r for r in closed.settled}
    assert [settled[slot].level_after for slot in (A, B, C, D, E, F)] == [
        1850,
        350,
        202,
        169,
        164,
        1425,
    ]
    assert "cleo" not in settled[A].flows
    flows = [
        {
            member: tuple(flows[flow] for flow in Flow)
            for member, flows in settled[slot].flows.items()
        }
        for slot in (A, B, C, D, E, F)
    ]
    nothing = (0, 0, 0, 0, 0, 0)
    assert flows == [
        {"ada": (0, 0, 0, 687, 1500, 413), "bo": (687, 0, 0, 0, 0, 0)},
        {
            "ada": (0, 750, 150, 0, 0, 0),
            "bo": (0, 250, 50, 0, 0, 0),
            "cleo": (0, 500, 700, 0, 0, 0),
        },
        {"ada": (253, 147, 0, 0, 0, 0), "bo": (252, 1, 0, 0, 0, 0), "cleo": (0, 0, 0, 505, 0, 0)},
        {"ada": nothing, "bo": (0, 33, 967, 0, 0, 0), "cleo": nothing},
        {"ada": (0, 5, 0, 0, 0, 0), "bo": nothing, "cleo": nothing},
        {"ada": (0, 0, 0, 67, 933, 0), "bo": (100, 0, 0, 0, 0, 0), "cleo": (0, 0, 0, 33, 468, 0)},
    ]


def test_the_bills(closed: ClosedMonth) -> None:
    lines = {bill.member.id: list(bill.lines.values()) for bill in closed.bills}
    assert lines == {
        "ada": [4, 21, 6, 2, -7, -19, -1, 720],
        "bo": [12, 7, 35, 1, 0, 0, 0, 360],
        "cleo": [0, 12, 27, 1, -5, -4, 0, 420],
    }
    assert [bill.energy[Line.LOSSES] for bill in closed.bills] == [163, 54, 73]
    assert [bill.balance for bill in closed.bills] == [666, 565, 451]
    assert [bill.due for bill in closed.bills] == [666, 565, 0]
    assert [bill.carried_out for bill in closed.bills] == [0, 0, 451]


def test_the_statement(closed: ClosedMonth) -> None:
    assert list(closed.statement.totals.values()) == [16, 40, 68, 4, -12, -23, -1, 1500]
    assert (closed.statement.grid, closed.statement.fund) == (67, 1525)
