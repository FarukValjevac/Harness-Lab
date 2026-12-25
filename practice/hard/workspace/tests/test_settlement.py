from collections.abc import Mapping
from datetime import date

import pytest

from lumen.flows import Flow
from lumen.metering import MeterBook, Net, Reading
from lumen.settlement import SettledInterval, settle_day, settle_interval, settle_month
from tests.samples import BATTERY, MARCH, at, member, quiet_month

DAY = date(2026, 3, 3)
ADA, BO, CLEO = member("ada", 3), member("bo", 1), member("cleo", 2)


def settle(nets: Mapping[str, Net], level: int) -> SettledInterval:
    everyone = {m.id: nets.get(m.id, Net()) for m in (ADA, BO, CLEO)}
    return settle_interval(at(DAY), [ADA, BO, CLEO], everyone, BATTERY, level)


def flow(result: SettledInterval, flow: Flow) -> list[int]:
    """One flow of ada, bo and cleo."""
    return [result.flows[member][flow] for member in ("ada", "bo", "cleo")]


def test_a_surplus_goes_to_the_pool_then_the_battery_then_the_grid() -> None:
    """R4.1, R4.2"""
    result = settle({"ada": Net(surplus=2600), "bo": Net(need=700)}, level=0)
    assert flow(result, Flow.POOL_GIVEN) == [700, 0, 0]
    assert flow(result, Flow.BATTERY_GIVEN) == [1500, 0, 0]
    assert flow(result, Flow.GRID_SOLD) == [400, 0, 0]
    assert (result.lost, result.level_after) == (150, 1350)


def test_givers_are_split_by_surplus_and_then_by_what_they_have_left() -> None:
    """R4.6"""
    nets = {"ada": Net(surplus=1000), "bo": Net(need=100), "cleo": Net(surplus=501)}
    result = settle(nets, level=9000)
    assert flow(result, Flow.POOL_GIVEN) == [67, 0, 33]
    assert flow(result, Flow.BATTERY_GIVEN) == [740, 0, 371]
    assert flow(result, Flow.GRID_SOLD) == [193, 0, 97]
    assert result.level_after == BATTERY.capacity


def test_too_little_surplus_is_shared_in_equal_parts() -> None:
    """R4.4"""
    nets = {"ada": Net(need=400), "bo": Net(need=253), "cleo": Net(surplus=505)}
    assert flow(settle(nets, level=0), Flow.POOL_TAKEN) == [253, 252, 0]


def test_an_unused_right_is_not_passed_on() -> None:
    """R5.5, R5.6"""
    result = settle({"bo": Net(need=1000)}, level=600)
    assert flow(result, Flow.BATTERY_TAKEN) == [0, 100, 0]
    assert flow(result, Flow.GRID_BOUGHT) == [0, 900, 0]
    assert result.level_after == 500


def test_an_empty_battery_gives_nothing_and_a_full_one_accepts_nothing() -> None:
    """R5.1"""
    short = settle({"ada": Net(need=50)}, level=0)
    assert (flow(short, Flow.GRID_BOUGHT), short.level_after) == ([50, 0, 0], 0)
    full = settle({"ada": Net(surplus=50)}, level=BATTERY.capacity)
    assert (flow(full, Flow.GRID_SOLD), full.level_after) == ([50, 0, 0], BATTERY.capacity)


def test_accounts_name_who_gave_and_who_took() -> None:
    """R4.8"""
    result = settle({"ada": Net(surplus=2600), "bo": Net(need=700)}, level=0)
    assert result.accounts() == {
        "member ada": 2600,
        "member bo": -700,
        "member cleo": 0,
        "grid": -400,
        "battery": -1350,
        "loss": -150,
    }


def test_the_level_passes_from_slot_to_slot_and_day_to_day() -> None:
    """R5.1"""
    use = {("ada", date(2026, 3, 1), 95): (1000, 0), ("ada", date(2026, 3, 2), 0): (0, 60)}
    book = MeterBook([ADA], quiet_month([ADA], MARCH, use))
    settled = settle_month(MARCH, [ADA], book, BATTERY, 0)
    assert [result.level_after for result in settled[94:98]] == [0, 900, 840, 840]


@pytest.mark.parametrize(
    ("day", "slots"), [(date(2026, 3, 29), 92), (DAY, 96), (date(2026, 10, 25), 100)]
)
def test_every_slot_of_the_day_is_settled(day: date, slots: int) -> None:
    """R1.4"""
    book = MeterBook([ADA], [Reading("ada", at(day), 0, 40)])
    settled = settle_day(day, [ADA], book, BATTERY, 0)
    assert [result.interval.slot for result in settled] == list(range(slots))
    assert sum(result.total(Flow.GRID_BOUGHT) for result in settled) == 40 * slots


def test_a_member_is_settled_from_the_day_after_joining() -> None:
    """R2.4, R2.6: what a guest produces on the joining day stays outside the pool."""
    guest = member("ada", joined=DAY)
    readings = [Reading("ada", at(date(2026, 3, d)), 500, 0) for d in (3, 4)]
    book = MeterBook([guest], readings)
    assert all(not r.flows for r in settle_day(DAY, [guest], book, BATTERY, 0))
    assert settle_day(date(2026, 3, 4), [guest], book, BATTERY, 0)[0].level_after == 450
