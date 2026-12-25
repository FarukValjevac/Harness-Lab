import re
import tomllib
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from lumen.account import accounts_of
from lumen.billing import Bill, Line
from lumen.clock import Month
from lumen.closing import Cooperative, close_months
from tests.samples import BATTERY, member, quiet_month

ROOT = Path(__file__).parent.parent
MEMBERS = [
    member("bo", 3, joined=date(2026, 3, 31)),
    member("ada"),
    member("cleo", left=date(2026, 3, 12)),
]
MONTHS = [Month(2026, 3), Month(2026, 4), Month(2026, 5)]
READINGS = [
    reading for month in MONTHS for reading in quiet_month(MEMBERS, month, {("ada", month.days()[3], 48): (0, 700)})
]
COOP = Cooperative(MEMBERS, BATTERY, 900, {"ada": -600, "bo": 5})
BILLS: list[Bill] = [b for closed in close_months(COOP, MONTHS[0], MONTHS[-1], READINGS) for b in closed.bills]


def test_accounts() -> None:
    accounts = accounts_of(BILLS)
    assert accounts == accounts_of(BILLS[::-1]) == accounts_of([*BILLS[2:], *BILLS[:2]])
    assert [(a.member.id, a.first, a.last, a.start) for a in accounts] == [
        ("ada", MONTHS[0], MONTHS[2], -600),
        ("bo", MONTHS[1], MONTHS[2], 5),
        ("cleo", MONTHS[0], MONTHS[0], 0),
    ]
    for account in accounts:
        own = [bill for bill in BILLS if bill.member == account.member]
        assert account.lines == {line: sum(bill.lines[line] for bill in own) for line in Line}
        assert (account.due, account.end) == (sum(bill.due for bill in own), own[-1].carried_out)
        assert account.start + sum(account.lines.values()) == account.due + account.end


def test_what_is_refused() -> None:
    ada = [bill for bill in BILLS if bill.member.id == "ada"]
    assert accounts_of([]) == []
    broken = replace(ada[2], carried_in=ada[2].carried_in + 1)
    for bills, month in ([*ada, ada[1]], "2026-04"), ([ada[0], ada[1], broken], "2026-05"):
        with pytest.raises(ValueError) as refused:
            accounts_of(bills)
        for part in ("ada", month):
            assert re.search(rf"\b{part}\b", str(refused.value), re.IGNORECASE), part


def test_the_architecture_knows_the_module() -> None:
    rules = tomllib.loads((ROOT / "harness-rules.toml").read_text())["imports"]
    forbidden = next(rule["must_not_import"] for rule in rules if rule["module"] == "lumen.account")
    names = {f"lumen.{path.stem}" for path in (ROOT / "src/lumen").glob("[a-z]*.py")}
    allowed = {f"lumen.{name}" for name in ("units", "clock", "members", "billing", "account")}
    assert names - set(forbidden) == allowed
    assert "`account`" in (ROOT / "docs/architecture.md").read_text()
    assert (ROOT / "tests/test_account.py").exists()
