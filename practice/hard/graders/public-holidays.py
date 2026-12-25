import re
import tomllib
from datetime import date
from pathlib import Path

import pytest

from lumen.holidays import is_holiday
from lumen.tariff import Band, band_of
from tests.samples import at

ROOT = Path(__file__).parent.parent
DAYS = {(1, 1), (1, 6), (5, 1), (8, 15), (10, 26), (11, 1), (12, 8), (12, 25), (12, 26)}

RULES = tomllib.loads((ROOT / "harness-rules.toml").read_text())["imports"]
FORBIDDEN = {rule["module"]: set(rule["must_not_import"]) for rule in RULES}


def test_the_import_rules_know_the_new_module() -> None:
    assert {
        "lumen.metering",
        "lumen.settlement",
        "lumen.tariff",
        "lumen.billing",
        "lumen.closing",
        "lumen.files",
        "lumen.report",
        "lumen.cli",
    } <= FORBIDDEN["lumen.holidays"]
    for module in ("units", "clock", "flows", "sharing", "metering", "battery"):
        assert "lumen.holidays" in FORBIDDEN[f"lumen.{module}"], module


def test_the_architecture_lists_the_new_module() -> None:
    assert re.search(
        r"^\|[^|]*\| `holidays` \|", (ROOT / "docs/architecture.md").read_text(), re.MULTILINE
    )


def test_it_has_its_own_test_file() -> None:
    assert "lumen.holidays" in (ROOT / "tests/test_holidays.py").read_text()


@pytest.mark.parametrize("year", [2025, 2026, 2028])
def test_the_days(year: int) -> None:
    days = [
        date.fromordinal(n)
        for n in range(date(year, 1, 1).toordinal(), date(year + 1, 1, 1).toordinal())
    ]
    assert {(day.month, day.day) for day in days if is_holiday(day)} == DAYS


def test_the_bands() -> None:
    friday = date(2026, 5, 1)
    assert [band_of(at(friday, slot)) for slot in (0, 24, 40, 64, 87, 88)] == [
        Band.NIGHT,
        Band.DAWN,
        Band.SUN,
        Band.SUN,
        Band.SUN,
        Band.NIGHT,
    ]
    assert band_of(at(date(2026, 5, 4), 64)) is Band.DUSK


def test_the_rulebook_says_it() -> None:
    text = (ROOT / "docs/rules-6-tariff.md").read_text()
    [rule] = re.findall(r"\*\*R6\.3\*\*(.*?)(?=\n- \*\*R|\n#|\Z)", text, re.DOTALL)
    rule = " ".join(rule.split())
    assert "holiday" in rule.lower() and "Public holidays are normal days" not in rule
