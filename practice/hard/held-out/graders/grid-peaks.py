import re
import tomllib
from datetime import date
from pathlib import Path

import pytest

from lumen.clock import Month
from lumen.closing import Cooperative, close_month
from lumen.peaks import Peak, peak_hours
from tests.samples import BATTERY, MARCH, at, member, quiet_month

ROOT = Path(__file__).parent.parent

RULES = tomllib.loads((ROOT / "harness-rules.toml").read_text())["imports"]
FORBIDDEN = {rule["module"]: set(rule["must_not_import"]) for rule in RULES}


def test_the_import_rules_know_the_new_module() -> None:
    assert {
        "lumen.tariff",
        "lumen.billing",
        "lumen.closing",
        "lumen.files",
        "lumen.report",
        "lumen.cli",
    } <= FORBIDDEN["lumen.peaks"]
    for module in ("units", "clock", "members", "metering", "battery", "settlement", "tariff"):
        assert "lumen.peaks" in FORBIDDEN[f"lumen.{module}"], module


def test_the_architecture_lists_the_new_module() -> None:
    assert re.search(
        r"^\|[^|]*\| `peaks` \|", (ROOT / "docs/architecture.md").read_text(), re.MULTILINE
    )


def test_it_has_its_own_test_file() -> None:
    assert "lumen.peaks" in (ROOT / "tests/test_peaks.py").read_text()


def test_the_largest_hours() -> None:
    members = [member("ada"), member("bo")]
    day, other = date(2026, 3, 4), date(2026, 3, 3)
    use = {
        ("ada", day, 4): (0, 100),
        ("bo", day, 7): (0, 150),
        ("ada", day, 8): (0, 240),
        ("bo", other, 95): (0, 250),
        ("ada", date(2026, 3, 29), 8): (0, 9),
    }
    settled = close_month(
        Cooperative(members, BATTERY), MARCH, quiet_month(members, MARCH, use)
    ).settled
    expected = [
        Peak(at(other, 92), 250),
        Peak(at(day, 4), 250),
        Peak(at(day, 8), 240),
        Peak(at(date(2026, 3, 29), 8), 9),
    ]
    assert peak_hours(settled, 9) == expected
    assert peak_hours(settled, 2) == expected[:2]


def test_the_doubled_hour() -> None:
    day = date(2026, 10, 25)
    use = {("ada", day, 11): (0, 100), ("ada", day, 12): (0, 101)}
    settled = close_month(
        Cooperative([member("ada")], BATTERY),
        Month(2026, 10),
        quiet_month([member("ada")], Month(2026, 10), use),
    ).settled
    assert peak_hours(settled, 5) == [Peak(at(day, 12), 101), Peak(at(day, 8), 100)]


@pytest.mark.parametrize("count", [0, -1])
def test_no_hours_are_refused(count: int) -> None:
    with pytest.raises(ValueError, match="^[a-z]"):
        peak_hours([], count)
