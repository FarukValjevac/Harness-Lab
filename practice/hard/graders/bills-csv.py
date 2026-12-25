import ast
import re
import tomllib
from datetime import date
from pathlib import Path

from lumen.closing import Cooperative, close_month
from lumen.export import bills_csv
from lumen.members import Kind
from tests.samples import BATTERY, MARCH, member, quiet_month

ROOT = Path(__file__).parent.parent
RULES = tomllib.loads((ROOT / "harness-rules.toml").read_text())["imports"]
FORBIDDEN = {rule["module"]: set(rule["must_not_import"]) for rule in RULES}


def test_the_rows() -> None:
    members = [member("bo", kind=Kind.HEARTH), member("ada", 2)]
    use = {("ada", date(2026, 3, 29), 9): (0, 1200), ("ada", date(2026, 3, 3), 48): (21_050, 0)}
    coop = Cooperative(members, BATTERY, 300, {"ada": -700})
    closed = close_month(coop, MARCH, quiet_month(members, MARCH, use))
    assert bills_csv(closed.bills).split("\n") == [
        "member,month,line,kwh,euros",
        "ada,2026-03,pool taken,0.000,0.00",
        "ada,2026-03,battery taken,1.000,0.25",
        "ada,2026-03,grid bought,0.200,0.07",
        "ada,2026-03,losses,0.100,0.01",
        "ada,2026-03,pool given,0.000,0.00",
        "ada,2026-03,battery given,1.500,-0.12",
        "ada,2026-03,grid sold,19.550,-0.59",
        "ada,2026-03,fee,,6.30",
        "bo,2026-03,pool taken,0.000,0.00",
        "bo,2026-03,battery taken,0.000,0.00",
        "bo,2026-03,grid bought,0.000,0.00",
        "bo,2026-03,losses,0.050,0.01",
        "bo,2026-03,pool given,0.000,0.00",
        "bo,2026-03,battery given,0.000,0.00",
        "bo,2026-03,grid sold,0.000,0.00",
        "bo,2026-03,fee,,3.60",
        "",
    ]
    assert bills_csv([]) == "member,month,line,kwh,euros\n"


def test_the_import_rules_know_the_new_module() -> None:
    assert {"lumen.files", "lumen.closing", "lumen.cli"} <= FORBIDDEN["lumen.export"]
    for module in (
        "units",
        "clock",
        "members",
        "settlement",
        "tariff",
        "billing",
        "closing",
        "files",
    ):
        assert "lumen.export" in FORBIDDEN[f"lumen.{module}"], module


def test_the_architecture_lists_the_new_module() -> None:
    assert re.search(
        r"^\|[^|]*\| `export` \|", (ROOT / "docs/architecture.md").read_text(), re.MULTILINE
    )


def test_only_report_turns_money_into_text() -> None:
    tree = ast.parse((ROOT / "src/lumen/export.py").read_text())
    names = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "lumen.report"
        for alias in node.names
    }
    assert "money" in names


def test_it_has_its_own_test_file() -> None:
    assert "bills_csv" in (ROOT / "tests/test_export.py").read_text()
