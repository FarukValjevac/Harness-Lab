import re
import tomllib
from datetime import date
from pathlib import Path

from lumen.closing import Cooperative, close_month
from lumen.settlement import SettledInterval
from lumen.supply import own_share
from tests.samples import BATTERY, MARCH, member, quiet_month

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
    } <= FORBIDDEN["lumen.supply"]
    for module in ("units", "clock", "members", "metering", "battery", "settlement", "tariff"):
        assert "lumen.supply" in FORBIDDEN[f"lumen.{module}"], module


def test_the_architecture_lists_the_new_module() -> None:
    assert re.search(r"^\|[^|]*\| `supply` \|", (ROOT / "docs/architecture.md").read_text(), re.MULTILINE)


def test_it_has_its_own_test_file() -> None:
    assert "lumen.supply" in (ROOT / "tests/test_supply.py").read_text()


def settled(members: list[str], use: dict[tuple[str, date, int], tuple[int, int]]) -> list[SettledInterval]:
    people = [member(id) for id in members]
    return close_month(Cooperative(people, BATTERY), MARCH, quiet_month(people, MARCH, use)).settled


def test_the_parts() -> None:
    day = date(2026, 3, 3)
    use = {
        ("ada", day, 40): (1000, 0),
        ("bo", day, 40): (0, 600),
        ("cleo", day, 40): (0, 300),
        ("bo", day, 80): (0, 400),
        ("cleo", day, 80): (0, 1),
        ("dot", day, 90): (0, 7000),
    }
    found = own_share(settled(["zoe", "dot", "cleo", "bo", "ada"], use))
    assert found == {"bo": 61, "cleo": 100, "dot": 0}
    assert list(found) == ["bo", "cleo", "dot"]


def test_the_order_comes_from_the_ids_alone() -> None:
    use = {("zoe", date(2026, 3, 3), 1): (0, 50), ("ada", date(2026, 3, 9), 1): (0, 50)}
    results = settled(["ada", "zoe"], use)
    assert list(own_share(results)) == list(own_share(results[::-1])) == ["ada", "zoe"]
    assert own_share([]) == {}


def test_who_joins_during_the_month_has_the_same_place() -> None:
    people = [member("zoe"), member("ada", joined=date(2026, 3, 10))]
    use = {("zoe", date(2026, 3, 3), 1): (0, 50), ("ada", date(2026, 3, 20), 1): (0, 50)}
    closed = close_month(Cooperative(people, BATTERY), MARCH, quiet_month(people, MARCH, use))
    assert list(own_share(closed.settled)) == ["ada", "zoe"]
