"""Write bills, statements and settled days as plain text."""

from collections.abc import Sequence

from lumen.billing import Bill, Line
from lumen.flows import Flow
from lumen.settlement import SettledInterval
from lumen.statement import Statement
from lumen.tariff import band_of
from lumen.units import Cents, WattHours

WIDTH = 40


def money(amount: Cents) -> str:
    """Cents as euros, for example -12.05."""
    sign = "-" if amount < 0 else ""
    euros, cents = divmod(abs(amount), 100)
    return f"{sign}{euros}.{cents:02}"


def energy(amount: WattHours) -> str:
    """Watt-hours as kilowatt-hours with all three decimals, for example 1.050 kWh."""
    return f"{amount // 1000}.{amount % 1000:03} kWh"


def bill_text(bill: Bill) -> str:
    """One member's bill."""
    rows = [f"{bill.member.name} ({bill.member.id}), {bill.month}", "-" * WIDTH]
    for line in Line:
        amount = "" if line is Line.FEE else energy(bill.energy[line])
        rows.append(_row(line.value, amount, bill.lines[line]))
    rows += [
        "-" * WIDTH,
        _row("carried from last month", "", bill.carried_in),
        _row("due", "", bill.due),
        _row("carried to next month", "", bill.carried_out),
    ]
    return "\n".join(rows)


def statement_text(statement: Statement, month: str, level: WattHours) -> str:
    """The month's statement for the whole cooperative."""
    return "\n".join(
        [
            f"Lumen Collective, {month}",
            "-" * WIDTH,
            *(_row(line.value, "", statement.totals[line]) for line in Line),
            "-" * WIDTH,
            _row("to the grid", "", statement.grid),
            _row("to the fund", "", statement.fund),
            f"battery at the end of the month: {energy(level)}",
        ]
    )


def _row(label: str, amount: str, cents: Cents) -> str:
    return (
        f"{label:<14}{amount:>14}{money(cents):>12}" if amount else f"{label:<28}{money(cents):>12}"
    )


def day_text(settled: Sequence[SettledInterval]) -> str:
    """One row per interval of a day: band, flows in Wh, loss and battery level."""
    heads = ["slot", "time", "band", *(flow.value for flow in Flow), "lost", "level"]
    rows = [
        [
            str(result.interval.slot),
            result.interval.starts_at.strftime("%H:%M"),
            band_of(result.interval).value,
            *(str(result.total(flow)) for flow in Flow),
            str(result.lost),
            str(result.level_after),
        ]
        for result in settled
    ]
    return "\n".join(
        "  ".join(f"{cell:>{len(head)}}" for cell, head in zip(row, heads, strict=True))
        for row in [heads, *rows]
    )
