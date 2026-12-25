"""Settle who gave and who took how much energy in every slot (rules 4 and 5)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from lumen.battery import Battery, loss_of, rights
from lumen.clock import Interval, Month, intervals_of
from lumen.flows import GIVEN, TAKEN, Flow
from lumen.members import Member, active_on
from lumen.metering import MeterBook, Net
from lumen.sharing import share_equally, split_by_weight
from lumen.units import WattHours


@dataclass(frozen=True)
class SettledInterval:
    """The result of one interval: every active member's flows, and what happened to the battery."""

    interval: Interval
    flows: Mapping[str, Mapping[Flow, WattHours]]
    level_before: WattHours
    level_after: WattHours
    lost: WattHours

    def total(self, flow: Flow) -> WattHours:
        """One flow, summed over the members."""
        return sum(member[flow] for member in self.flows.values())

    def accounts(self) -> dict[str, WattHours]:
        """What each account gave, minus what it took; the sum is exactly zero (R4.8)."""
        accounts = {
            f"member {member}": sum(flows[f] for f in GIVEN) - sum(flows[f] for f in TAKEN)
            for member, flows in self.flows.items()
        }
        accounts["grid"] = self.total(Flow.GRID_BOUGHT) - self.total(Flow.GRID_SOLD)
        accounts["battery"] = self.level_before - self.level_after
        accounts["loss"] = -self.lost
        return accounts


def settle_interval(
    interval: Interval,
    active: Sequence[Member],
    nets: Mapping[str, Net],
    battery: Battery,
    level: WattHours,
) -> SettledInterval:
    """Settle one interval, from the battery level before it (R4.1 to R4.7)."""
    surpluses = {member.id: nets[member.id].surplus for member in active}
    needs = {member.id: nets[member.id].need for member in active}
    shared = min(sum(surpluses.values()), sum(needs.values()))

    pool_given = split_by_weight(shared, surpluses)
    left_to_give = _minus(surpluses, pool_given)
    accepted = battery.accepts(sum(left_to_give.values()), level)
    battery_given = split_by_weight(accepted, left_to_give)

    pool_taken = share_equally(shared, needs)
    left_to_cover = _minus(needs, pool_taken)
    allowed = rights(battery.offer(level), active)
    battery_taken = {member: min(allowed[member], left_to_cover[member]) for member in allowed}

    by_flow = {
        Flow.POOL_TAKEN: pool_taken,
        Flow.BATTERY_TAKEN: battery_taken,
        Flow.GRID_BOUGHT: _minus(left_to_cover, battery_taken),
        Flow.POOL_GIVEN: pool_given,
        Flow.BATTERY_GIVEN: battery_given,
        Flow.GRID_SOLD: _minus(left_to_give, battery_given),
    }
    lost = loss_of(accepted)
    return SettledInterval(
        interval=interval,
        flows={m.id: {flow: amounts[m.id] for flow, amounts in by_flow.items()} for m in active},
        level_before=level,
        level_after=level + accepted - lost - sum(battery_taken.values()),
        lost=lost,
    )


def _minus(
    amounts: Mapping[str, WattHours], taken: Mapping[str, WattHours]
) -> dict[str, WattHours]:
    return {member: amount - taken[member] for member, amount in amounts.items()}


def settle_day(
    day: date, members: list[Member], book: MeterBook, battery: Battery, level: WattHours
) -> list[SettledInterval]:
    """Settle every slot of a day; the battery's level passes from slot to slot (R5.1)."""
    active = active_on(members, day)
    nets = {member.id: book.day_of(member.id, day) for member in active}
    settled = []
    for interval in intervals_of(day):
        now = {member: slots[interval.slot] for member, slots in nets.items()}
        settled.append(settle_interval(interval, active, now, battery, level))
        level = settled[-1].level_after
    return settled


def settle_month(
    month: Month, members: list[Member], book: MeterBook, battery: Battery, level: WattHours
) -> list[SettledInterval]:
    """Settle every slot of a month, from the battery level at its start."""
    battery.check_level(level)
    settled: list[SettledInterval] = []
    for day in month.days():
        settled += settle_day(day, members, book, battery, level)
        level = settled[-1].level_after
    return settled
