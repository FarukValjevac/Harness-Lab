import re
import tomllib
from datetime import date
from pathlib import Path

from lumen.clock import Month
from lumen.closing import Cooperative, close_month
from lumen.settlement import SettledInterval
from lumen.streaks import longest_streaks
from tests.samples import BATTERY, MARCH, Use, member, quiet_month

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
    } <= FORBIDDEN["lumen.streaks"]
    for module in ("units", "clock", "flows", "sharing", "members", "metering", "battery"):
        assert "lumen.streaks" in FORBIDDEN[f"lumen.{module}"], module


def test_the_architecture_lists_the_new_module() -> None:
    assert re.search(
        r"^\|[^|]*\| `streaks` \|", (ROOT / "docs/architecture.md").read_text(), re.MULTILINE
    )


def test_it_has_its_own_test_file() -> None:
    assert "lumen.streaks" in (ROOT / "tests/test_streaks.py").read_text()


def settled(use: Use, month: Month = MARCH, *guests: int) -> list[SettledInterval]:
    members = [
        member("bo"),
        member("ada"),
        *(member("cleo", joined=date(2026, 3, day)) for day in guests),
    ]
    return close_month(
        Cooperative(members, BATTERY), month, quiet_month(members, month, use)
    ).settled


def test_the_longest_streak() -> None:
    use = {("ada", date(2026, 3, day), 95): (0, 1) for day in (5, 20)} | {
        ("bo", date(2026, 3, day), 0): (0, 9) for day in (1, 2, 31)
    }
    found = longest_streaks(settled(use, MARCH, 10))
    assert list(found.items()) == [("ada", 14), ("bo", 28), ("cleo", 21)]


def test_energy_from_the_pool_is_no_reason_to_end_it() -> None:
    day = date(2026, 3, 9)
    assert (
        longest_streaks(settled({("ada", day, 48): (500, 0), ("bo", day, 48): (0, 500)}))["bo"]
        == 31
    )


def test_members_without_a_day_are_left_out() -> None:
    use = {("ada", day, 4): (0, 1) for day in MARCH.days()}
    assert longest_streaks(settled(use)) == {"bo": 31}
    assert longest_streaks([]) == {}


def test_a_missing_day_ends_it() -> None:
    days = [result for result in settled({}) if result.interval.day.day not in (8, 20)]
    assert longest_streaks(days) == {"ada": 11, "bo": 11}


def test_it_goes_on_in_the_next_month() -> None:
    both = [*settled({}), *settled({("ada", date(2026, 4, 3), 0): (0, 1)}, Month(2026, 4))]
    assert longest_streaks(both) == {"ada": 33, "bo": 61}
