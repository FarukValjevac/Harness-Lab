"""Readings of the meters, and what each member has too much or too little of (rules 3)."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from lumen.clock import Interval, intervals_of
from lumen.members import Kind, Member
from lumen.units import WattHours

CRUMB_LIMIT: WattHours = 10


@dataclass(frozen=True)
class Reading:
    """What one member produced and used in one interval."""

    member: str
    interval: Interval
    produced: WattHours
    used: WattHours

    def __post_init__(self) -> None:
        if self.produced < 0 or self.used < 0:
            raise ValueError(f"{self.member}: a reading must not be negative")


@dataclass(frozen=True)
class Net:
    """What is left in an interval after a member's own production covered their own use (R3.5)."""

    surplus: WattHours = 0
    need: WattHours = 0


def net_of(produced: WattHours, used: WattHours) -> Net:
    """The surplus or the need; a surplus that is only a crumb counts as nothing (R3.5, R3.6)."""
    if produced < used:
        return Net(need=used - produced)
    surplus = produced - used
    return Net(surplus=surplus if surplus >= CRUMB_LIMIT else 0)


class MeterBook:
    """All readings of a set of members, by member and day."""

    def __init__(self, members: Iterable[Member], readings: Iterable[Reading]) -> None:
        self._kinds = {member.id: member.kind for member in members}
        self._days: dict[tuple[str, date], dict[int, Reading]] = {}
        for reading in readings:
            self._add(reading)

    def _add(self, reading: Reading) -> None:
        """Take in a reading, or refuse it (R3.1, R3.2)."""
        kind = self._kinds.get(reading.member)
        if kind is None:
            raise ValueError(f"reading of an unknown member: {reading.member}")
        if kind is Kind.HEARTH and reading.produced:
            raise ValueError(f"{reading.member}: a hearth member cannot produce energy")
        day, slot = reading.interval.day, reading.interval.slot
        slots = self._days.setdefault((reading.member, day), {})
        if slot in slots:
            raise ValueError(f"{reading.member}: two readings for {day} slot {slot}")
        slots[slot] = reading

    def day_of(self, member: str, day: date) -> list[Net]:
        """The member's net energy in every slot of a day, missing readings filled in."""
        read = self._days.get((member, day))
        if not read:
            raise ValueError(f"{member}: no readings on {day}")
        nets = []
        last_used = read[min(read)].used
        for interval in intervals_of(day):
            reading = read.get(interval.slot)
            if reading is None:
                nets.append(net_of(0, last_used))  # R3.3
            else:
                nets.append(net_of(reading.produced, reading.used))
                last_used = reading.used
        return nets
