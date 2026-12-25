"""Days, slots and clock times, with the two days on which the clock changes (rules 1)."""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, time, timedelta

SLOTS_PER_HOUR = 4
NORMAL_DAY_SLOTS = 96
CHANGE_SLOT = 8
"""The slot that starts when 02:00 is reached for the first time: the clock changes from here on."""
SUNDAY = 6


def is_short_day(day: date) -> bool:
    """The last Sunday of March, without the hour from 02:00 to 03:00."""
    return day.month == 3 and _is_last_sunday(day)


def is_long_day(day: date) -> bool:
    """The last Sunday of October, with that hour twice."""
    return day.month == 10 and _is_last_sunday(day)


def _is_last_sunday(day: date) -> bool:
    return day.weekday() == SUNDAY and (day + timedelta(days=7)).month != day.month


def slots_in(day: date) -> int:
    """How many slots a day has (R1.4)."""
    if is_short_day(day):
        return NORMAL_DAY_SLOTS - SLOTS_PER_HOUR
    if is_long_day(day):
        return NORMAL_DAY_SLOTS + SLOTS_PER_HOUR
    return NORMAL_DAY_SLOTS


@dataclass(frozen=True, order=True)
class Interval:
    """One slot of one day."""

    day: date
    slot: int

    def __post_init__(self) -> None:
        if not 0 <= self.slot < slots_in(self.day):
            raise ValueError(f"{self.day} has no slot {self.slot}")

    @property
    def starts_at(self) -> time:
        """The clock time at which the slot starts (R1.5)."""
        slot = self.slot
        if is_short_day(self.day) and slot >= CHANGE_SLOT:
            slot += SLOTS_PER_HOUR
        elif is_long_day(self.day) and slot >= CHANGE_SLOT + SLOTS_PER_HOUR:
            slot -= SLOTS_PER_HOUR
        hour, quarter = divmod(slot, SLOTS_PER_HOUR)
        return time(hour, quarter * 15)

    @property
    def in_bridge_hour(self) -> bool:
        """The first hour after the clock went forward (R1.6)."""
        return is_short_day(self.day) and 0 <= self.slot - CHANGE_SLOT < SLOTS_PER_HOUR

    @property
    def in_gift_hour(self) -> bool:
        """The second hour from 02:00 to 03:00 (R1.7)."""
        first = CHANGE_SLOT + SLOTS_PER_HOUR
        return is_long_day(self.day) and 0 <= self.slot - first < SLOTS_PER_HOUR


def intervals_of(day: date) -> Iterator[Interval]:
    """Every slot of a day, in order."""
    return (Interval(day, slot) for slot in range(slots_in(day)))


@dataclass(frozen=True, order=True)
class Month:
    """A billing month (R1.8)."""

    year: int
    number: int

    @classmethod
    def parse(cls, text: str) -> "Month":
        """Read a month written as YYYY-MM."""
        try:
            first = date.fromisoformat(f"{text}-01")
        except ValueError:
            raise ValueError(f"not a month (YYYY-MM): {text}") from None
        return cls(first.year, first.month)

    def __str__(self) -> str:
        return f"{self.year:04}-{self.number:02}"

    def __contains__(self, day: date) -> bool:
        return (day.year, day.month) == (self.year, self.number)

    @property
    def is_december(self) -> bool:
        return self.number == 12

    def days(self) -> list[date]:
        """Every day of the month, in order."""
        first = date(self.year, self.number, 1)
        month = (first + timedelta(days=offset) for offset in range(31))
        return [day for day in month if day in self]
