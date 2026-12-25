"""What must hold for any members, readings and battery."""

from dataclasses import dataclass
from datetime import date

from hypothesis import given
from hypothesis import strategies as st

from lumen.battery import Battery
from lumen.billing import Line, bill_month
from lumen.clock import Interval, Month, slots_in
from lumen.flows import GIVEN, TAKEN, Flow
from lumen.members import Kind, Member
from lumen.metering import Net, net_of
from lumen.settlement import SettledInterval, settle_interval
from lumen.sharing import share_equally, split_by_weight
from lumen.statement import state
from lumen.tariff import price_of
from lumen.units import round_to_cents
from tests.samples import member

IDS = ["ada", "bo", "cleo", "dot", "eli"]
DAYS = [date(2026, 3, 3), date(2026, 3, 15), date(2026, 3, 29), date(2026, 10, 25)]
WH = st.integers(0, 3000)


@dataclass(frozen=True)
class Case:
    """Some settled intervals, one after the other, with the net energy that went in."""

    members: list[Member]
    battery: Battery
    nets: list[dict[str, Net]]
    settled: list[SettledInterval]


@st.composite
def cases(draw: st.DrawFn, days: list[date] = DAYS) -> Case:
    ids = draw(st.lists(st.sampled_from(IDS), min_size=1, unique=True))
    members = [
        member(id, draw(st.integers(1, 20)), draw(st.sampled_from(Kind))) for id in sorted(ids)
    ]
    battery = Battery(draw(st.integers(0, 5000)), draw(st.integers(0, 2000)))
    level = draw(st.integers(0, battery.capacity))
    nets, settled = [], []
    for _ in range(draw(st.integers(1, 8))):
        day = draw(st.sampled_from(days))
        interval = Interval(day, draw(st.integers(0, slots_in(day) - 1)))
        now = {m.id: net_of(draw(WH) if m.kind is Kind.ROOF else 0, draw(WH)) for m in members}
        nets.append(now)
        settled.append(settle_interval(interval, members, now, battery, level))
        level = settled[-1].level_after
    return Case(members, battery, nets, settled)


@given(cases())
def test_every_interval_sums_to_exactly_zero(case: Case) -> None:
    """R4.8"""
    for result in case.settled:
        assert sum(result.accounts().values()) == 0


@given(cases())
def test_flows_cover_exactly_what_the_meter_says(case: Case) -> None:
    """R4.7"""
    for nets, result in zip(case.nets, case.settled, strict=True):
        for id, flows in result.flows.items():
            assert min(flows.values()) >= 0
            assert sum(flows[flow] for flow in GIVEN) == nets[id].surplus
            assert sum(flows[flow] for flow in TAKEN) == nets[id].need


@given(cases())
def test_nobody_takes_energy_the_pool_did_not_have(case: Case) -> None:
    """R4.1, R5.4"""
    for nets, result in zip(case.nets, case.settled, strict=True):
        surplus = sum(net.surplus for net in nets.values())
        assert result.total(Flow.POOL_TAKEN) == result.total(Flow.POOL_GIVEN) <= surplus
        offer = min(result.level_before, case.battery.limit)
        assert result.total(Flow.BATTERY_TAKEN) <= offer


@given(cases())
def test_the_battery_stays_between_empty_and_its_capacity(case: Case) -> None:
    """R5.1"""
    for result in case.settled:
        assert 0 <= result.level_after <= case.battery.capacity
        assert result.total(Flow.BATTERY_GIVEN) <= case.battery.limit


@given(cases(days=[date(2026, 3, 3), date(2026, 3, 15), date(2026, 3, 29)]))
def test_the_bills_of_a_month_add_up_to_the_pools_money(case: Case) -> None:
    """R7.6, R7.10, R7.11"""
    bills = bill_month(Month(2026, 3), case.members, case.settled, {})
    statement = state(bills)
    for flow in Flow:
        exact = sum(r.total(flow) * price_of(flow, r.interval) for r in case.settled)
        expected = round_to_cents(exact if flow in TAKEN else -exact)
        assert statement.totals[Line(flow.value)] == expected
    lost = sum(result.lost for result in case.settled)
    assert sum(bill.energy[Line.LOSSES] for bill in bills) == lost
    assert statement.totals[Line.LOSSES] == round_to_cents(lost * 15)
    assert sum(bill.balance for bill in bills) == statement.grid + statement.fund


AMOUNTS = st.dictionaries(st.sampled_from(IDS), WH, min_size=1)


@given(st.integers(0, 10_000), AMOUNTS)
def test_equal_parts_hand_out_everything_that_is_needed(amount: int, needs: dict[str, int]) -> None:
    """R4.4"""
    shares = share_equally(amount, needs)
    assert sum(shares.values()) == min(amount, sum(needs.values()))
    assert all(0 <= shares[id] <= needs[id] for id in needs)


@given(st.data(), AMOUNTS)
def test_a_split_hands_out_everything_and_never_more_than_the_weight(
    data: st.DataObject, weights: dict[str, int]
) -> None:
    """R4.5, R4.6"""
    amount = data.draw(st.integers(0, sum(weights.values())))
    shares = split_by_weight(amount, weights)
    assert sum(shares.values()) == amount
    assert all(0 <= shares[id] <= weights[id] for id in weights)
