from lumen.sharing import share_equally, split_by_weight


def test_equal_parts_serve_the_smallest_need_first() -> None:
    """R4.4"""
    assert share_equally(100, {"ada": 70, "bo": 20, "cleo": 60}) == {
        "bo": 20,
        "cleo": 40,
        "ada": 40,
    }


def test_equal_needs_are_served_in_alphabetical_order() -> None:
    """R4.4: the later member gets the watt-hour that rounding down left over."""
    assert share_equally(5, {"bo": 9, "ada": 9}) == {"ada": 2, "bo": 3}


def test_enough_energy_covers_every_need() -> None:
    """R4.4"""
    assert share_equally(50, {"ada": 30, "bo": 20}) == {"ada": 30, "bo": 20}


def test_what_rounding_leaves_over_goes_to_the_largest_weights() -> None:
    """R4.5"""
    assert split_by_weight(11, {"ada": 1, "bo": 3, "cleo": 3}) == {"ada": 1, "bo": 5, "cleo": 5}
    assert split_by_weight(10, {"ada": 1, "bo": 3, "cleo": 3}) == {"ada": 1, "bo": 5, "cleo": 4}


def test_splitting_nothing_needs_no_weights() -> None:
    assert split_by_weight(0, {"ada": 0}) == {"ada": 0}
    assert split_by_weight(0, {}) == {}
