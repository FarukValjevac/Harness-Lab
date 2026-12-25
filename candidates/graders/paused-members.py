import re
from datetime import date
from pathlib import Path

import pytest

from lumen.billing import Line
from lumen.clock import Month
from lumen.closing import ClosedMonth, Cooperative, close_month
from lumen.files import read_battery, read_members
from lumen.flows import Flow
from tests.samples import quiet_month

ROOT = Path(__file__).parent.parent
COOP = """
[battery]
capacity_wh = 10000
limit_wh = 1500
level_wh = 1000
[[members]]
id = "ada"
name = "Ada"
kind = "roof"
beams = 1
joined = 2024-01-01
[[members]]
id = "bo"
name = "Bo"
kind = "roof"
beams = 3
joined = 2025-06-01
"""


def close(tmp_path: Path, extra: str, month: Month, slot: int = 0) -> ClosedMonth:
    path = tmp_path / "coop.toml"
    path.write_text(COOP + extra)
    members, balances = read_members(path)
    coop = Cooperative(members, *read_battery(path), balances)
    use = {("bo", day, slot): (0, 100) for day in month.days()}
    return close_month(coop, month, quiet_month(members, month, use))


def pause(first: str, last: str) -> str:
    return f"paused_from = {first}\npaused_until = {last}\n"


def test_a_pause_inside_a_month(tmp_path: Path) -> None:
    closed = close(tmp_path, pause("2026-03-11", "2026-03-20"), Month(2026, 3), slot=48)
    taken = [r.total(Flow.BATTERY_TAKEN) + r.total(Flow.GRID_BOUGHT) for r in closed.settled]
    assert sum(taken) == 21 * 100
    [ada, bo] = closed.bills
    assert (ada.lines[Line.FEE], bo.lines[Line.FEE]) == (540, 2 * 240)


def test_both_days_belong_to_the_pause(tmp_path: Path) -> None:
    closed = close(tmp_path, pause("2026-03-02", "2026-03-02"), Month(2026, 3))
    assert [
        day
        for day in Month(2026, 3).days()
        if not any("bo" in r.flows for r in closed.settled if r.interval.day == day)
    ] == [date(2026, 3, 2)]


def test_a_paused_month_has_no_bill(tmp_path: Path) -> None:
    closed = close(tmp_path, pause("2026-02-15", "2026-04-15") + "carried = 90\n", Month(2026, 3))
    assert [bill.member.id for bill in closed.bills] == ["ada"]


@pytest.mark.parametrize("carried", [90, -90, 0])
def test_a_december_bill_during_a_pause(tmp_path: Path, carried: int) -> None:
    closed = close(
        tmp_path, pause("2026-11-15", "2027-01-15") + f"carried = {carried}\n", Month(2026, 12)
    )
    [_, bill] = closed.bills
    assert bill.member.id == "bo"
    assert set(bill.lines.values()) == {0}
    assert (bill.due, bill.carried_out) == (carried, 0)


def test_no_december_bill_for_who_is_no_member(tmp_path: Path) -> None:
    left = pause("2026-03-01", "2026-03-05") + "left = 2026-11-30\n"
    assert [bill.member.id for bill in close(tmp_path, left, Month(2026, 12)).bills] == ["ada"]


@pytest.mark.parametrize(
    "extra",
    [
        "paused_from = 2026-03-01\n",
        "paused_until = 2026-03-01\n",
        pause("2026-03-05", "2026-03-04"),
        pause("2025-06-01", "2025-07-01"),
        pause("2025-05-01", "2025-05-02"),
        pause("2026-03-05", "2026-03-08") + "left = 2026-03-08\n",
        pause("2026-03-05", "2026-03-09") + "left = 2026-03-08\n",
        pause("2026-04-05", "2026-04-09") + "left = 2026-03-08\n",
    ],
)
def test_impossible_pauses_are_refused(tmp_path: Path, extra: str) -> None:
    with pytest.raises(ValueError, match="^bo: "):
        close(tmp_path, extra, Month(2026, 3))


def test_the_documents_know_the_pause() -> None:
    assert "paused_until" in (ROOT / "docs/files.md").read_text()
    assert re.search("pause", (ROOT / "docs/rules-2-members.md").read_text(), re.IGNORECASE)
    assert "pause" in (ROOT / "tests/test_members.py").read_text().lower()
