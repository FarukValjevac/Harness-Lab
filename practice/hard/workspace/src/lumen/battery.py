"""The shared battery: what it accepts, what it loses and who may take from it (rules 5)."""

from collections.abc import Sequence
from dataclasses import dataclass

from lumen.members import Member
from lumen.units import WattHours


@dataclass(frozen=True)
class Battery:
    """The battery's fixed properties; its level is passed in and returned by the settlement."""

    capacity: WattHours
    limit: WattHours
    """The most that goes in or comes out in one slot."""

    def __post_init__(self) -> None:
        if self.capacity < 0 or self.limit < 0:
            raise ValueError("the battery's capacity and limit must not be negative")

    def check_level(self, level: WattHours) -> None:
        if not 0 <= level <= self.capacity:
            raise ValueError(f"the battery level must be 0 to {self.capacity} Wh, not {level}")

    def accepts(self, surplus: WattHours, level: WattHours) -> WattHours:
        """How much of a surplus goes into the battery, before the loss (R5.2)."""
        free_room = self.capacity - level
        return min(surplus, self.limit, free_room * 10 // 9)

    def offer(self, level: WattHours) -> WattHours:
        """How much may come out in one slot (R5.4)."""
        return min(level, self.limit)


def loss_of(accepted: WattHours) -> WattHours:
    """What is lost of the energy that goes in (R5.3)."""
    return accepted // 10


def rights(offer: WattHours, active: Sequence[Member]) -> dict[str, WattHours]:
    """How much of the offer each active member may take, by their beams (R5.5)."""
    all_beams = sum(member.beams for member in active)
    return {member.id: offer * member.beams // all_beams for member in active}
