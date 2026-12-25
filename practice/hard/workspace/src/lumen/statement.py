"""The month's statement: where the money of all bills goes (R7.10, R7.11)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from lumen.billing import Bill, Line
from lumen.units import Cents

GRID_LINES = (Line.GRID_BOUGHT, Line.GRID_SOLD)


@dataclass(frozen=True)
class Statement:
    """Every line summed over the bills of a month."""

    totals: Mapping[Line, Cents]

    @property
    def grid(self) -> Cents:
        """What the cooperative passes on to the grid; negative when the grid pays."""
        return sum(self.totals[line] for line in GRID_LINES)

    @property
    def fund(self) -> Cents:
        """What the cooperative's fund gains or loses."""
        return sum(cents for line, cents in self.totals.items() if line not in GRID_LINES)


def state(bills: Sequence[Bill]) -> Statement:
    return Statement({line: sum(bill.lines[line] for bill in bills) for line in Line})
