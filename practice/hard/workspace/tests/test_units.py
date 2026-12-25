import pytest

from lumen.units import charge, round_to_cents


def test_charge_is_in_thousandths_of_a_cent() -> None:
    """R1.2"""
    assert charge(250, 18) == 4500


@pytest.mark.parametrize(
    ("millicents", "cents"),
    [(0, 0), (12_499, 12), (12_500, 12), (12_501, 13), (-12_499, -12), (-12_500, -13), (500, 0)],
)
def test_half_a_cent_goes_in_the_members_favour(millicents: int, cents: int) -> None:
    """R7.5"""
    assert round_to_cents(millicents) == cents
