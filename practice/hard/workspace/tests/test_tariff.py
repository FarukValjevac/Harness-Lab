from datetime import date

import pytest

from lumen.clock import Interval
from lumen.flows import Flow
from lumen.members import Kind
from lumen.tariff import Band, band_of, fee_per_third, price_of
from tests.samples import at

TUESDAY = date(2026, 3, 3)
SUNDAY = date(2026, 3, 15)
SHORT_DAY = date(2026, 3, 29)
LONG_DAY = date(2026, 10, 25)


@pytest.mark.parametrize(
    ("interval", "band"),
    [
        (at(TUESDAY, 0), Band.NIGHT),
        (at(TUESDAY, 23), Band.NIGHT),
        (at(TUESDAY, 24), Band.DAWN),
        (at(TUESDAY, 39), Band.DAWN),
        (at(TUESDAY, 40), Band.SUN),
        (at(TUESDAY, 63), Band.SUN),
        (at(TUESDAY, 64), Band.DUSK),
        (at(TUESDAY, 87), Band.DUSK),
        (at(TUESDAY, 88), Band.NIGHT),
    ],
)
def test_a_band_includes_its_start_and_not_its_end(interval: Interval, band: Band) -> None:
    """R6.1, R6.2"""
    assert band_of(interval) is band


def test_sundays_have_no_dusk() -> None:
    """R6.3"""
    assert [band_of(at(SUNDAY, slot)) for slot in (64, 87, 88)] == [Band.SUN, Band.SUN, Band.NIGHT]


def test_the_bridge_hour_is_dawn() -> None:
    """R6.4"""
    bands = [band_of(at(SHORT_DAY, slot)) for slot in (7, 8, 11, 12)]
    assert bands == [Band.NIGHT, Band.DAWN, Band.DAWN, Band.NIGHT]


def test_the_gift_hour_is_the_second_one_only() -> None:
    """R6.5"""
    bands = [band_of(at(LONG_DAY, slot)) for slot in (8, 11, 12, 15, 16)]
    assert bands == [Band.NIGHT, Band.NIGHT, Band.GIFT, Band.GIFT, Band.NIGHT]


@pytest.mark.parametrize(
    ("day", "slot", "band"),
    [(SHORT_DAY, 20, Band.DAWN), (SHORT_DAY, 36, Band.SUN), (LONG_DAY, 28, Band.DAWN)],
)
def test_bands_follow_the_clock_and_not_the_slot_on_change_days(
    day: date, slot: int, band: Band
) -> None:
    """R1.5, R6.1"""
    assert band_of(at(day, slot)) is band
    assert band_of(at(day, slot - 1)) is not band


@pytest.mark.parametrize(
    ("interval", "prices"),
    [
        (at(TUESDAY, 0), [18, 21, 29, 14, 10, 4]),
        (at(TUESDAY, 30), [22, 25, 34, 17, 12, 6]),
        (at(TUESDAY, 50), [12, 19, 27, 9, 8, 3]),
        (at(TUESDAY, 70), [26, 24, 39, 21, 13, 7]),
        (at(LONG_DAY, 12), [0, 0, 29, 0, 0, 4]),
    ],
)
def test_prices_of_each_band(interval: Interval, prices: list[int]) -> None:
    """R6.6"""
    order = [
        Flow.POOL_TAKEN,
        Flow.BATTERY_TAKEN,
        Flow.GRID_BOUGHT,
        Flow.POOL_GIVEN,
        Flow.BATTERY_GIVEN,
        Flow.GRID_SOLD,
    ]
    assert [price_of(flow, interval) for flow in order] == prices


def test_the_fee_depends_on_kind_and_beams() -> None:
    """R6.8"""
    assert fee_per_third(Kind.ROOF, 3) == 240
    assert fee_per_third(Kind.HEARTH, 1) == 120
