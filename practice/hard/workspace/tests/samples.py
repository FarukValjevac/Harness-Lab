"""Members, readings and quiet months for the tests."""

from collections.abc import Mapping
from datetime import date

from lumen.battery import Battery
from lumen.clock import Interval, Month, intervals_of
from lumen.members import Kind, Member
from lumen.metering import Reading

BATTERY = Battery(capacity=10_000, limit=1_500)
LONG_AGO = date(2024, 1, 1)
MARCH = Month(2026, 3)

type Use = Mapping[tuple[str, date, int], tuple[int, int]]
"""Produced and used Wh by member, day and slot."""


def member(
    id: str,
    beams: int = 1,
    kind: Kind = Kind.ROOF,
    joined: date = LONG_AGO,
    left: date | None = None,
) -> Member:
    return Member(id, id.title(), kind, beams, joined, left)


def quiet_month(members: list[Member], month: Month, use: Use) -> list[Reading]:
    """A reading for every member and slot of the month: those in `use`, and 0 for all others."""
    return [
        Reading(m.id, interval, *use.get((m.id, interval.day, interval.slot), (0, 0)))
        for m in members
        for day in month.days()
        for interval in intervals_of(day)
    ]


def at(day: date, slot: int = 0) -> Interval:
    return Interval(day, slot)
