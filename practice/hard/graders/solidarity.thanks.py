import re
import tomllib
from datetime import date
from pathlib import Path

from lumen.closing import Cooperative, close_month
from lumen.members import Kind, Member
from lumen.thanks import thanks_text
from tests.samples import BATTERY, LONG_AGO, MARCH, quiet_month

ROOT = Path(__file__).parent.parent

RULES = tomllib.loads((ROOT / "harness-rules.toml").read_text())["imports"]
FORBIDDEN = {rule["module"]: set(rule["must_not_import"]) for rule in RULES}


def test_the_import_rules_know_the_new_module() -> None:
    assert {"lumen.closing", "lumen.files", "lumen.cli"} <= FORBIDDEN["lumen.thanks"]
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
        assert "lumen.thanks" in FORBIDDEN[f"lumen.{module}"], module


def test_the_architecture_lists_the_new_module() -> None:
    assert re.search(
        r"^\|[^|]*\| `thanks` \|", (ROOT / "docs/architecture.md").read_text(), re.MULTILINE
    )


def test_it_has_its_own_test_file() -> None:
    assert "lumen.thanks" in (ROOT / "tests/test_thanks.py").read_text()


def test_the_text() -> None:
    people = {"zoe": 100, "bo": 50, "ada": 50, "cleo": 0}
    members = [
        Member(id, f"{id.title()} Quill", Kind.ROOF, 1, LONG_AGO, solidarity=share)
        for id, share in people.items()
    ]
    members.append(Member("eli", "Eli", Kind.HEARTH, 1, LONG_AGO))
    day = date(2026, 3, 3)
    use = {(id, day, 48): (10_000, 0) for id in people} | {("eli", day, 48): (0, 40_000)}
    bills = close_month(
        Cooperative(members, BATTERY), MARCH, quiet_month(members, MARCH, use)
    ).bills
    expected = ["Zoe Quill gave 0.90", "Ada Quill gave 0.45", "Bo Quill gave 0.45"]
    assert thanks_text(bills).splitlines() == thanks_text(bills[::-1]).splitlines() == expected
    assert thanks_text([]) == "nobody gave this month"
