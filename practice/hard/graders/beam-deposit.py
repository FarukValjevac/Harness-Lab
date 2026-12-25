import re
import tomllib
from datetime import date
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from lumen.clock import Month
from lumen.deposit import deposit_due
from lumen.members import Kind, active_in
from tests.samples import MARCH, member

ROOT = Path(__file__).parent.parent

RULES = tomllib.loads((ROOT / "harness-rules.toml").read_text())["imports"]
FORBIDDEN = {rule["module"]: set(rule["must_not_import"]) for rule in RULES}


def test_the_import_rules_know_the_new_module() -> None:
    assert {
        "lumen.metering",
        "lumen.battery",
        "lumen.settlement",
        "lumen.billing",
        "lumen.statement",
        "lumen.closing",
        "lumen.files",
        "lumen.report",
        "lumen.cli",
    } <= FORBIDDEN["lumen.deposit"]
    for module in (
        "units",
        "clock",
        "flows",
        "sharing",
        "members",
        "metering",
        "battery",
        "settlement",
    ):
        assert "lumen.deposit" in FORBIDDEN[f"lumen.{module}"], module


def test_the_architecture_lists_the_new_module() -> None:
    assert re.search(
        r"^\|[^|]*\| `deposit` \|", (ROOT / "docs/architecture.md").read_text(), re.MULTILINE
    )


def test_it_has_its_own_test_file() -> None:
    assert "lumen.deposit" in (ROOT / "tests/test_deposit.py").read_text()


@pytest.mark.parametrize(
    ("beams", "kind", "amount"),
    [
        (1, Kind.ROOF, 400),
        (12, Kind.ROOF, 4800),
        (13, Kind.ROOF, 5000),
        (3, Kind.HEARTH, 750),
        (20, Kind.HEARTH, 5000),
    ],
)
def test_the_amount(beams: int, kind: Kind, amount: int) -> None:
    bo = member("bo", beams, kind, joined=date(2026, 2, 28), left=date(2026, 5, 1))
    assert [deposit_due(bo, Month(2026, number)) for number in range(1, 8)] == [
        0,
        0,
        amount,
        0,
        -amount,
        0,
        0,
    ]


YEAR = [Month(2026, number) for number in range(1, 13)]


@given(
    st.dates(date(2026, 1, 1), date(2026, 11, 29)), st.dates(date(2026, 1, 2), date(2026, 12, 31))
)
def test_it_goes_with_the_first_and_the_last_bill(joined: date, left: date) -> None:
    if left <= joined:
        return
    bo = member("bo", joined=joined, left=left)
    billed = [month for month in YEAR if active_in([bo], month)]
    expected = dict.fromkeys(YEAR, 0)
    if len(billed) > 1:
        expected |= {billed[0]: 400, billed[-1]: -400}
    assert {month: deposit_due(bo, month) for month in YEAR} == expected


def test_a_member_who_stays_gets_nothing_back() -> None:
    assert deposit_due(member("ada", joined=date(2025, 12, 31)), Month(2026, 1)) == 400
    assert deposit_due(member("ada"), MARCH) == 0


def test_the_rulebook_says_it() -> None:
    text = (ROOT / "docs/rules-6-tariff.md").read_text()
    assert re.search(r"\*\*R6\.9\*\*[^#]*deposit", text, re.IGNORECASE)
