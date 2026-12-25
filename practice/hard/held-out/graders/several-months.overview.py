import re
import tomllib
from pathlib import Path

from lumen.account import Account
from lumen.billing import Line
from lumen.clock import Month
from lumen.overview import overview_csv
from tests.samples import member

ROOT = Path(__file__).parent.parent

RULES = tomllib.loads((ROOT / "harness-rules.toml").read_text())["imports"]
FORBIDDEN = {rule["module"]: set(rule["must_not_import"]) for rule in RULES}


def test_the_import_rules_know_the_new_module() -> None:
    assert {"lumen.closing", "lumen.files", "lumen.cli"} <= FORBIDDEN["lumen.overview"]
    for module in (
        "units",
        "clock",
        "members",
        "settlement",
        "tariff",
        "billing",
        "account",
        "closing",
        "files",
    ):
        assert "lumen.overview" in FORBIDDEN[f"lumen.{module}"], module


def test_the_architecture_lists_the_new_module() -> None:
    assert re.search(
        r"^\|[^|]*\| `overview` \|", (ROOT / "docs/architecture.md").read_text(), re.MULTILINE
    )


def test_it_has_its_own_test_file() -> None:
    assert "lumen.overview" in (ROOT / "tests/test_overview.py").read_text()


def test_the_rows() -> None:
    lines = dict.fromkeys(Line, 0)
    accounts = [
        Account(
            member=member("bo"),
            first=Month(2026, 3),
            last=Month(2026, 5),
            start=-1,
            lines=lines,
            due=1205,
            end=7,
        ),
        Account(
            member=member("ada"),
            first=Month(2026, 12),
            last=Month(2026, 12),
            start=0,
            lines=lines,
            due=-1205,
            end=0,
        ),
    ]
    assert (
        overview_csv(accounts)
        == "member,first,last,start,due,end\nbo,2026-03,2026-05,-0.01,12.05,0.07\nada,2026-12,2026-12,0.00,-12.05,0.00\n"
    )
    assert overview_csv([]) == "member,first,last,start,due,end\n"
