"""What energy and membership cost: bands, prices and fees (rules 6)."""

from datetime import time
from enum import StrEnum

from lumen.clock import SUNDAY, Interval
from lumen.flows import Flow
from lumen.members import Kind
from lumen.units import Cents, CentsPerKwh


class Band(StrEnum):
    NIGHT = "night"
    DAWN = "dawn"
    SUN = "sun"
    DUSK = "dusk"
    GIFT = "gift"


BAND_STARTS = (
    (time(22), Band.NIGHT),
    (time(16), Band.DUSK),
    (time(10), Band.SUN),
    (time(6), Band.DAWN),
    (time(0), Band.NIGHT),
)
"""When each band starts, the latest first (R6.1)."""

PRICES: dict[Band, dict[Flow, CentsPerKwh]] = {
    # The columns are in the order of Flow: pool, battery and grid taken, then the same three given.
    Band.NIGHT: dict(zip(Flow, (18, 21, 29, 14, 10, 4), strict=True)),
    Band.DAWN: dict(zip(Flow, (22, 25, 34, 17, 12, 6), strict=True)),
    Band.SUN: dict(zip(Flow, (12, 19, 27, 9, 8, 3), strict=True)),
    Band.DUSK: dict(zip(Flow, (26, 24, 39, 21, 13, 7), strict=True)),
    Band.GIFT: dict(zip(Flow, (0, 0, 29, 0, 0, 4), strict=True)),
}
"""Cents per kilowatt-hour of each flow (R6.6), before the sign: credits are positive here too."""

LOSS_PRICE: CentsPerKwh = 15

BASE_FEE: dict[Kind, Cents] = {Kind.ROOF: 150, Kind.HEARTH: 90}
BEAM_FEE: Cents = 30


def band_of(interval: Interval) -> Band:
    """The band that prices an interval (R6.1 to R6.5)."""
    if interval.in_gift_hour:
        return Band.GIFT
    if interval.in_bridge_hour:
        return Band.DAWN
    band = next(band for start, band in BAND_STARTS if interval.starts_at >= start)
    if band is Band.DUSK and interval.day.weekday() == SUNDAY:
        return Band.SUN
    return band


def price_of(flow: Flow, interval: Interval) -> CentsPerKwh:
    return PRICES[band_of(interval)][flow]


def fee_per_third(kind: Kind, beams: int) -> Cents:
    """The fee for one counted third of a month (R6.8)."""
    return BASE_FEE[kind] + BEAM_FEE * beams
