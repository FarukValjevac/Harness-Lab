import re
import tomllib
from datetime import date
from pathlib import Path

import pytest

from lumen.clock import Month
from lumen.metering import Reading
from lumen.silence import silent_days
from tests.samples import MARCH, at, member, quiet_month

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
    } <= FORBIDDEN["lumen.silence"]
    for module in ("units", "clock", "flows", "sharing", "members", "metering", "battery"):
        assert "lumen.silence" in FORBIDDEN[f"lumen.{module}"], module


def test_the_architecture_lists_the_new_module() -> None:
    assert re.search(
        r"^\|[^|]*\| `silence` \|", (ROOT / "docs/architecture.md").read_text(), re.MULTILINE
    )


def test_it_has_its_own_test_file() -> None:
    assert "lumen.silence" in (ROOT / "tests/test_silence.py").read_text()


def test_the_days_without_a_reading() -> None:
    members = [
        member("cleo"),
        member("bo", joined=date(2026, 3, 29)),
        member("ada", left=date(2026, 3, 2)),
    ]
    readings = [
        r
        for r in quiet_month(members, MARCH, {})
        if (r.member, r.interval.day.day)
        not in {("cleo", 9), ("cleo", 4), ("bo", 29), ("bo", 30), ("ada", 2), ("ada", 3)}
    ]
    found = silent_days(iter(members), iter(readings), MARCH)
    assert list(found.items()) == [
        ("ada", [date(2026, 3, 2)]),
        ("bo", [date(2026, 3, 30)]),
        ("cleo", [date(2026, 3, 4), date(2026, 3, 9)]),
    ]


def test_one_reading_is_enough() -> None:
    readings = [Reading("ada", at(day, 40), 0, 0) for day in Month(2026, 2).days()]
    assert silent_days([member("ada")], readings, Month(2026, 2)) == {}
    assert silent_days([member("ada")], readings, MARCH) == {"ada": MARCH.days()}


def test_unknown_members_are_refused() -> None:
    with pytest.raises(ValueError, match="bo"):
        silent_days([member("ada")], [Reading("bo", at(date(2026, 3, 1)), 0, 0)], MARCH)
