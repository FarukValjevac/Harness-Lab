"""The six ways energy moves between a member and the rest of the cooperative (R4.7)."""

from enum import StrEnum


class Flow(StrEnum):
    POOL_TAKEN = "pool taken"
    BATTERY_TAKEN = "battery taken"
    GRID_BOUGHT = "grid bought"
    POOL_GIVEN = "pool given"
    BATTERY_GIVEN = "battery given"
    GRID_SOLD = "grid sold"


TAKEN = (Flow.POOL_TAKEN, Flow.BATTERY_TAKEN, Flow.GRID_BOUGHT)
"""The flows that cover a need. The member pays for them."""

GIVEN = (Flow.POOL_GIVEN, Flow.BATTERY_GIVEN, Flow.GRID_SOLD)
"""The flows a surplus goes to. The member is paid for them."""
