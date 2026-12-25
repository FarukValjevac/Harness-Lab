"""Who belongs to the cooperative, and which part of a month counts for them (rules 2)."""

import re
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from lumen.clock import Month

MOST_BEAMS = 20
DAYS_PER_THIRD = 10


class Kind(StrEnum):
    """Whether a member has panels (R2.1)."""

    ROOF = "roof"
    HEARTH = "hearth"


@dataclass(frozen=True)
class Member:
    id: str
    name: str
    kind: Kind
    beams: int
    joined: date
    left: date | None = None

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[a-z0-9]+", self.id):
            raise ValueError(f"member id must be lowercase letters and digits: {self.id!r}")
        if not 1 <= self.beams <= MOST_BEAMS:
            raise ValueError(f"{self.id}: beams must be 1 to {MOST_BEAMS}")
        if self.left is not None and self.left <= self.joined:
            raise ValueError(f"{self.id}: the leaving day must be after the joining day")

    def is_active(self, day: date) -> bool:
        """Active from the day after joining until the leaving day (R2.4, R2.5)."""
        return self.joined < day and (self.left is None or day <= self.left)

    def leaves_in(self, month: Month) -> bool:
        return self.left is not None and self.left in month


def active_on(members: list[Member], day: date) -> list[Member]:
    """The members active on a day, in alphabetical order (R2.3)."""
    return sorted((m for m in members if m.is_active(day)), key=lambda m: m.id)


def active_in(members: list[Member], month: Month) -> list[Member]:
    """The members with at least one active day in a month (R2.7), in alphabetical order."""
    return sorted((m for m in members if active_days(m, month)), key=lambda m: m.id)


def active_days(member: Member, month: Month) -> int:
    return sum(member.is_active(day) for day in month.days())


def beam_days(member: Member, month: Month) -> int:
    """The member's weight when the month's losses are shared (R2.9)."""
    return member.beams * active_days(member, month)


def counted_thirds(member: Member, month: Month) -> int:
    """How many thirds of the month have an active day (R2.8)."""
    return len({_third_of(day) for day in month.days() if member.is_active(day)})


def _third_of(day: date) -> int:
    """0, 1 or 2; a 31st belongs to the last third."""
    return min((day.day - 1) // DAYS_PER_THIRD, 2)
