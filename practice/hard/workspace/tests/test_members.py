from datetime import date

import pytest

from lumen.clock import Month
from lumen.members import active_days, active_in, active_on, beam_days, counted_thirds
from tests.samples import MARCH, member


def test_the_joining_day_does_not_count_and_the_leaving_day_does() -> None:
    """R2.4, R2.5"""
    bo = member("bo", joined=date(2026, 3, 10), left=date(2026, 3, 12))
    active = [day.day for day in MARCH.days() if bo.is_active(day)]
    assert active == [11, 12]


def test_joining_on_the_last_day_gives_no_bill_for_that_month() -> None:
    """R2.7"""
    bo = member("bo", joined=date(2026, 3, 31))
    assert active_in([bo], MARCH) == []
    assert active_in([bo], Month(2026, 4)) == [bo]


@pytest.mark.parametrize(
    ("joined", "left", "thirds"),
    [
        (date(2026, 2, 28), None, 3),
        (date(2026, 3, 9), None, 3),
        (date(2026, 3, 10), None, 2),
        (date(2026, 3, 20), None, 1),
        (date(2026, 3, 30), None, 1),
        (date(2026, 1, 1), date(2026, 3, 1), 1),
        (date(2026, 3, 9), date(2026, 3, 11), 2),
        (date(2026, 3, 31), None, 0),
    ],
)
def test_a_third_counts_with_a_single_active_day(
    joined: date, left: date | None, thirds: int
) -> None:
    """R2.8"""
    assert counted_thirds(member("bo", joined=joined, left=left), MARCH) == thirds


def test_beam_days_are_beams_times_active_days() -> None:
    """R2.9"""
    cleo = member("cleo", beams=2, joined=date(2026, 3, 10))
    assert active_days(cleo, MARCH) == 21
    assert beam_days(cleo, MARCH) == 42


def test_members_come_in_alphabetical_order_of_their_ids() -> None:
    """R2.3"""
    ids = [m.id for m in active_on([member("bo"), member("a2"), member("ada")], date(2026, 3, 1))]
    assert ids == ["a2", "ada", "bo"]


@pytest.mark.parametrize("beams", [0, 21])
def test_beams_outside_1_to_20_are_refused(beams: int) -> None:
    """R2.2"""
    with pytest.raises(ValueError, match="beams"):
        member("bo", beams=beams)


@pytest.mark.parametrize("id", ["", "Bo", "b-o"])
def test_other_ids_than_lowercase_letters_and_digits_are_refused(id: str) -> None:
    """R2.1"""
    with pytest.raises(ValueError, match="member id"):
        member(id)


def test_leaving_on_the_joining_day_is_refused() -> None:
    """R2.5"""
    with pytest.raises(ValueError, match="leaving day"):
        member("bo", joined=date(2026, 3, 1), left=date(2026, 3, 1))
