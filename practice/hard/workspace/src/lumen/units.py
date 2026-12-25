"""Units of energy and money, and the one way to round money (R1.1, R1.2, R7.5)."""

type WattHours = int
type Cents = int
type CentsPerKwh = int
type Millicents = int
"""Thousandths of a cent: watt-hours times cents per kilowatt-hour, always exact."""


def charge(energy: WattHours, price: CentsPerKwh) -> Millicents:
    """What an amount of energy costs, not rounded yet."""
    return energy * price


def round_to_cents(amount: Millicents) -> Cents:
    """Round to the nearest cent; exactly half a cent goes in the member's favour (R7.5).

    Charges are positive and credits negative, so the member's favour is always downwards.
    """
    return -((500 - amount) // 1000)
