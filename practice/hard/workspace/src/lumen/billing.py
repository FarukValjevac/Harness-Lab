"""The members' monthly bills: eight lines, rounded once, and the balance (rules 7)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from lumen.clock import Month
from lumen.flows import TAKEN, Flow
from lumen.members import Member, active_in, beam_days, counted_thirds
from lumen.settlement import SettledInterval
from lumen.sharing import split_by_weight
from lumen.tariff import LOSS_PRICE, fee_per_third, price_of
from lumen.units import Cents, Millicents, WattHours, charge, round_to_cents

COLLECTED_FROM: Cents = 500
"""A smaller balance is carried over to the next month (R7.8)."""


class Line(StrEnum):
    """The lines of a bill, in the order they are printed (R7.1)."""

    POOL_TAKEN = Flow.POOL_TAKEN.value
    BATTERY_TAKEN = Flow.BATTERY_TAKEN.value
    GRID_BOUGHT = Flow.GRID_BOUGHT.value
    LOSSES = "losses"
    POOL_GIVEN = Flow.POOL_GIVEN.value
    BATTERY_GIVEN = Flow.BATTERY_GIVEN.value
    GRID_SOLD = Flow.GRID_SOLD.value
    FEE = "fee"


@dataclass(frozen=True)
class Bill:
    """What one member owes for one month. Charges are positive, credits negative."""

    member: Member
    month: Month
    energy: Mapping[Line, WattHours]
    """The watt-hours behind every line except the fee."""
    lines: Mapping[Line, Cents]
    carried_in: Cents

    @property
    def balance(self) -> Cents:
        """The carried balance plus the lines (R7.7)."""
        return self.carried_in + sum(self.lines.values())

    @property
    def due(self) -> Cents:
        """What the member pays now, or gets when it is negative (R7.8, R7.9)."""
        is_final = self.month.is_december or self.member.leaves_in(self.month)
        return self.balance if is_final or self.balance >= COLLECTED_FROM else 0

    @property
    def carried_out(self) -> Cents:
        return self.balance - self.due


def bill_month(
    month: Month,
    members: list[Member],
    settled: Sequence[SettledInterval],
    balances: Mapping[str, Cents],
) -> list[Bill]:
    """The bill of every member who was active in the month (R2.7), in alphabetical order."""
    billed = active_in(members, month)
    energy = {member.id: dict.fromkeys(_energy_lines(), 0) for member in billed}
    exact: dict[str, dict[Line, Millicents]] = {
        member.id: dict.fromkeys(_energy_lines(), 0) for member in billed
    }
    for result in settled:
        for flow in Flow:
            price = price_of(flow, result.interval)
            sign = 1 if flow in TAKEN else -1
            for member_id, flows in result.flows.items():
                energy[member_id][Line(flow.value)] += flows[flow]
                exact[member_id][Line(flow.value)] += sign * charge(flows[flow], price)

    lost = sum(result.lost for result in settled)
    for member_id, part in split_by_weight(
        lost, {m.id: beam_days(m, month) for m in billed}
    ).items():
        energy[member_id][Line.LOSSES] = part
        exact[member_id][Line.LOSSES] = charge(part, LOSS_PRICE)

    rounded = {
        line: round_line(billed, {member: lines[line] for member, lines in exact.items()})
        for line in _energy_lines()
    }
    return [
        Bill(
            member=member,
            month=month,
            energy=energy[member.id],
            lines={
                line: _fee(member, month) if line is Line.FEE else rounded[line][member.id]
                for line in Line
            },
            carried_in=balances.get(member.id, 0),
        )
        for member in billed
    ]


def _energy_lines() -> list[Line]:
    return [line for line in Line if line is not Line.FEE]


def _fee(member: Member, month: Month) -> Cents:
    """The fee for the counted thirds of the month (R7.4)."""
    return fee_per_third(member.kind, member.beams) * counted_thirds(member, month)


def round_line(members: Sequence[Member], exact: Mapping[str, Millicents]) -> dict[str, Cents]:
    """Round one line for every member so that the cents add up to the pool total (R7.5, R7.6)."""
    cents = {member: round_to_cents(amount) for member, amount in exact.items()}
    difference = round_to_cents(sum(exact.values())) - sum(cents.values())
    step = 1 if difference > 0 else -1
    in_turn = sorted((m for m in members if exact[m.id]), key=lambda m: (-m.beams, m.id))
    for member in in_turn[: abs(difference)]:
        cents[member.id] += step
    return cents
