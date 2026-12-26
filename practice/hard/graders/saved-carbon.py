import re
import tomllib
from datetime import date
from pathlib import Path

from lumen.clock import Month
from lumen.closing import Cooperative, close_month
from lumen.flows import Flow
from lumen.footprint import saved_per_kwh
from tests.samples import BATTERY, at, member, quiet_month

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
    } <= FORBIDDEN["lumen.footprint"]
    for module in ("units", "clock", "flows", "sharing", "members", "metering", "battery", "settlement"):
        assert "lumen.footprint" in FORBIDDEN[f"lumen.{module}"], module


def test_the_architecture_lists_the_new_module() -> None:
    assert re.search(r"^\|[^|]*\| `footprint` \|", (ROOT / "docs/architecture.md").read_text(), re.MULTILINE)


def test_it_has_its_own_test_file() -> None:
    assert "lumen.footprint" in (ROOT / "tests/test_footprint.py").read_text()


def test_the_grams_of_every_band() -> None:
    day, october = date(2026, 3, 3), date(2026, 10, 25)
    slots = [at(day), at(day, 30), at(day, 50), at(day, 70), at(october, 12)]
    for flow in Flow:
        saves = flow in (Flow.POOL_TAKEN, Flow.BATTERY_TAKEN)
        assert [saved_per_kwh(flow, slot) for slot in slots] == ([420, 380, 90, 510, 420] if saves else [0] * 5)


def test_what_a_month_saves() -> None:
    members, day = [member("ada"), member("bo")], date(2026, 10, 25)
    use = {
        ("ada", day, 12): (1000, 0),
        ("bo", day, 12): (0, 7),
        ("ada", day, 30): (1000, 0),
        ("bo", day, 30): (0, 7),
        ("ada", day, 90): (0, 100),
    }
    closed = close_month(Cooperative(members, BATTERY), Month(2026, 10), quiet_month(members, Month(2026, 10), use))
    # bo: 2.940 g and 2.660 g are 5.6 g; ada takes 100 Wh from the battery at 21:30 on a Sunday: 9 g
    assert closed.savings == {"ada": 9, "bo": 5}


def test_nobody_saves_without_taking() -> None:
    closed = close_month(
        Cooperative([member("ada")], BATTERY), Month(2026, 3), quiet_month([member("ada")], Month(2026, 3), {})
    )
    assert closed.savings == {"ada": 0}
