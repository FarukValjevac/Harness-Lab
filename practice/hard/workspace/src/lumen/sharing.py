"""The two ways the cooperative shares a number of watt-hours between members (R4.4, R4.5)."""

from collections.abc import Mapping

from lumen.units import WattHours


def share_equally(amount: WattHours, needs: Mapping[str, WattHours]) -> dict[str, WattHours]:
    """Hand out in equal parts, the smallest need first; nobody gets more than their need (R4.4)."""
    shares: dict[str, WattHours] = {}
    smallest_first = sorted(needs, key=lambda member: (needs[member], member))
    for served, member in enumerate(smallest_first):
        equal_part = amount // (len(needs) - served)
        shares[member] = min(needs[member], equal_part)
        amount -= shares[member]
    return shares


def split_by_weight(amount: WattHours, weights: Mapping[str, int]) -> dict[str, WattHours]:
    """Split all of an amount in proportion to the weights (R4.5).

    What rounding down leaves over goes to the largest weights, one watt-hour each.
    """
    if amount == 0:
        return dict.fromkeys(weights, 0)
    total = sum(weights.values())
    shares = {member: amount * weight // total for member, weight in weights.items()}
    left_over = amount - sum(shares.values())
    heaviest_first = sorted(weights, key=lambda member: (-weights[member], member))
    for member in heaviest_first[:left_over]:
        shares[member] += 1
    return shares
