"""Close a month: from the readings to the bills, the statement and the next month's start."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from lumen.battery import Battery
from lumen.billing import Bill, bill_month
from lumen.clock import Month
from lumen.members import Member
from lumen.metering import MeterBook, Reading
from lumen.settlement import SettledInterval, settle_month
from lumen.statement import Statement, state
from lumen.units import Cents, WattHours


@dataclass(frozen=True)
class Cooperative:
    """The members and the battery, as they are at the start of a month."""

    members: list[Member]
    battery: Battery
    level: WattHours = 0
    balances: Mapping[str, Cents] = field(default_factory=dict)
    """What each member's last bill carried over."""

    def __post_init__(self) -> None:
        self.battery.check_level(self.level)
        ids = [member.id for member in self.members]
        if len(set(ids)) != len(ids):
            raise ValueError("two members have the same id")
        if unknown := set(self.balances) - set(ids):
            raise ValueError(f"balance of an unknown member: {', '.join(sorted(unknown))}")


@dataclass(frozen=True)
class ClosedMonth:
    month: Month
    settled: list[SettledInterval]
    bills: list[Bill]
    statement: Statement

    @property
    def level(self) -> WattHours:
        """The battery level the next month starts with."""
        return self.settled[-1].level_after


def close_month(coop: Cooperative, month: Month, readings: Iterable[Reading]) -> ClosedMonth:
    """Meter, settle and bill one month."""
    book = MeterBook(coop.members, readings)
    settled = settle_month(month, coop.members, book, coop.battery, coop.level)
    bills = bill_month(month, coop.members, settled, coop.balances)
    return ClosedMonth(month, settled, bills, state(bills))
