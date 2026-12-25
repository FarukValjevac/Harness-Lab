import ast
import re
import tomllib
from datetime import date
from pathlib import Path

import pytest

from lumen.cli import main
from lumen.clock import Month
from lumen.closing import Cooperative, close_month
from lumen.report import band_text
from lumen.usage import taken_by
from tests.samples import BATTERY, MARCH, member, quiet_month

ROOT = Path(__file__).parent.parent

RULES = tomllib.loads((ROOT / "harness-rules.toml").read_text())["imports"]
FORBIDDEN = {rule["module"]: set(rule["must_not_import"]) for rule in RULES}


def test_the_import_rules_know_the_new_module() -> None:
    assert {
        "lumen.tariff",
        "lumen.billing",
        "lumen.statement",
        "lumen.closing",
        "lumen.files",
        "lumen.report",
        "lumen.cli",
    } <= FORBIDDEN["lumen.usage"]
    for module in (
        "units",
        "clock",
        "flows",
        "sharing",
        "members",
        "metering",
        "battery",
        "settlement",
        "tariff",
    ):
        assert "lumen.usage" in FORBIDDEN[f"lumen.{module}"], module


def test_the_architecture_lists_the_new_module() -> None:
    assert re.search(
        r"^\|[^|]*\| `usage` \|", (ROOT / "docs/architecture.md").read_text(), re.MULTILINE
    )


def test_it_has_its_own_test_file() -> None:
    assert "lumen.usage" in (ROOT / "tests/test_usage.py").read_text()


def test_usage_knows_no_prices_or_bands() -> None:
    tree = ast.parse((ROOT / "src/lumen/usage.py").read_text())
    found = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not found & {"lumen.tariff", "lumen.billing", "lumen.report"}


DAY = date(2026, 10, 25)
OCTOBER = Month(2026, 10)
USE = {
    ("ada", DAY, 12): (0, 1200),
    ("bo", DAY, 12): (0, 34),
    ("ada", DAY, 99): (0, 5),
    ("bo", DAY, 70): (900, 0),
    ("ada", DAY, 70): (0, 100),
}


def test_the_energy_of_every_band() -> None:
    members = [member("ada"), member("bo")]
    settled = close_month(
        Cooperative(members, BATTERY), OCTOBER, quiet_month(members, OCTOBER, USE)
    ).settled
    assert taken_by(settled, lambda interval: str(interval.slot)) == {
        "12": 1234,
        "70": 100,
        "99": 5,
    }
    assert band_text(settled).split("\n") == [
        "night              0.005 kWh",
        "sun                0.100 kWh",
        "gift               1.234 kWh",
    ]


def test_the_day_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    coop, readings = tmp_path / "coop.toml", tmp_path / "readings.csv"
    coop.write_text("""[battery]\ncapacity_wh = 0\nlimit_wh = 0\nlevel_wh = 0\n
[[members]]\nid = "ada"\nname = "Ada"\nkind = "roof"\nbeams = 1\njoined = 2024-01-01\n""")
    rows = [f"ada,{day},0,0,{7 if day.day == 3 else 0}" for day in MARCH.days()]
    rows.append("ada,2026-03-03,1,0,0")
    readings.write_text("\n".join(["member,day,slot,produced_wh,used_wh", *rows]) + "\n")
    assert main(["day", str(coop), str(readings), "2026-03-03"]) == 0
    assert capsys.readouterr().out.split("\n")[97:] == ["", "night              0.007 kWh", ""]
    assert main(["day", str(coop), str(readings), "2026-03-04"]) == 0
    assert len(capsys.readouterr().out.split("\n")) == 98
