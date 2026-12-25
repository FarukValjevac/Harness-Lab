import pytest

from lumen.battery import Battery, loss_of, rights
from tests.samples import BATTERY, member


def test_accepts_no_more_than_the_limit_and_the_surplus() -> None:
    """R5.2"""
    assert BATTERY.accepts(5000, level=0) == 1500
    assert BATTERY.accepts(700, level=0) == 700


@pytest.mark.parametrize(
    ("room", "accepted"), [(0, 0), (1, 1), (8, 8), (9, 10), (10, 11), (900, 1000)]
)
def test_charging_can_fill_the_battery_exactly(room: int, accepted: int) -> None:
    """R5.2, R5.3"""
    assert BATTERY.accepts(5000, BATTERY.capacity - room) == accepted
    assert accepted - loss_of(accepted) == room


@pytest.mark.parametrize(("accepted", "lost"), [(9, 0), (10, 1), (19, 1), (100, 10)])
def test_one_wh_is_lost_for_every_full_ten(accepted: int, lost: int) -> None:
    """R5.3"""
    assert loss_of(accepted) == lost


def test_the_offer_is_the_level_up_to_the_limit() -> None:
    """R5.4"""
    assert BATTERY.offer(1200) == 1200
    assert BATTERY.offer(9000) == 1500


def test_rights_follow_the_beams_of_all_active_members() -> None:
    """R5.5"""
    assert rights(100, [member("ada", 3), member("bo", 1), member("cleo", 2)]) == {
        "ada": 50,
        "bo": 16,
        "cleo": 33,
    }


def test_impossible_batteries_and_levels_are_refused() -> None:
    """R5.1"""
    with pytest.raises(ValueError, match="must not be negative"):
        Battery(capacity=-1, limit=0)
    for level in (-1, 10_001):
        with pytest.raises(ValueError, match="battery level"):
            BATTERY.check_level(level)
