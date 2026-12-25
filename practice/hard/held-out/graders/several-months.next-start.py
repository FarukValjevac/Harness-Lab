from datetime import date

from lumen.clock import Month
from lumen.closing import Cooperative, close_month
from tests.samples import BATTERY, MARCH, member, quiet_month


def test_what_is_handed_on() -> None:
    members = [
        member("ada"),
        member("bo", joined=date(2026, 4, 2)),
        member("cleo", left=date(2026, 3, 9)),
        member("dan", left=date(2026, 2, 9)),
        member("eve", 1),
    ]
    use = {("ada", date(2026, 3, 31), 91): (1000, 0)}
    balances = {"ada": -100, "bo": 70, "cleo": 10, "dan": -8, "eve": -540}
    coop = Cooperative(members, BATTERY, 50, balances)
    closed = close_month(coop, MARCH, quiet_month(members, MARCH, use))
    after = closed.next_start(coop)
    assert after.level == 950 and after.members == members and after.battery == BATTERY
    carried = {bill.member.id: bill.carried_out for bill in closed.bills}
    assert carried["ada"] and not carried["cleo"]
    expected = {"ada": carried["ada"], "eve": carried["eve"], "bo": 70, "dan": -8}
    assert dict(after.balances) == {member: cents for member, cents in expected.items() if cents}
    assert coop.balances == balances and coop.level == 50
    assert close_month(after, Month(2026, 4), quiet_month(members, Month(2026, 4), {})).bills
