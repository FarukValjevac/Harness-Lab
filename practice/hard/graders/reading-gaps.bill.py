import ast
from datetime import date
from pathlib import Path

from lumen.closing import Cooperative, close_month
from lumen.report import bill_text
from tests.samples import BATTERY, MARCH, member, quiet_month


def test_the_bill() -> None:
    members = [member("ada"), member("bo", joined=date(2026, 3, 30))]
    readings = [
        r
        for r in quiet_month(members, MARCH, {})
        if (r.member, r.interval.day.day, r.interval.slot)
        not in {("bo", 31, 0), ("bo", 31, 9), ("bo", 30, 1)}
    ]
    ada, bo = close_month(Cooperative(members, BATTERY), MARCH, readings).bills
    assert (ada.slots, ada.filled, bo.slots, bo.filled) == (2972, 0, 96, 2)
    assert bill_text(bo).splitlines()[-1] == "no reading in 2 of 96 slots"
    assert bill_text(ada).splitlines()[-1].startswith("carried to next month")


def test_money_is_not_built_on_readings() -> None:
    tree = ast.parse((Path(__file__).parent.parent / "src/lumen/billing.py").read_text())
    names = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert "lumen.metering" not in names
