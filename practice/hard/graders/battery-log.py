import re
import tomllib
from datetime import date
from pathlib import Path

import pytest

from lumen.levels import read_levels
from tests.samples import at

ROOT = Path(__file__).parent.parent

RULES = tomllib.loads((ROOT / "harness-rules.toml").read_text())["imports"]
FORBIDDEN = {rule["module"]: set(rule["must_not_import"]) for rule in RULES}


def test_the_import_rules_know_the_new_module() -> None:
    assert {"lumen.report", "lumen.cli"} <= FORBIDDEN["lumen.levels"]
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
        "billing",
        "statement",
    ):
        assert "lumen.levels" in FORBIDDEN[f"lumen.{module}"], module


def test_the_architecture_lists_the_new_module() -> None:
    assert re.search(
        r"^\|[^|]*\| `levels` \|", (ROOT / "docs/architecture.md").read_text(), re.MULTILINE
    )


def test_it_has_its_own_test_file() -> None:
    assert "lumen.levels" in (ROOT / "tests/test_levels.py").read_text()


def test_the_sample() -> None:
    day = date(2026, 3, 29)
    found = read_levels(ROOT / "docs/samples/levels.txt")
    assert found == {at(day, 7): 8120, at(day, 8): 8120, at(day, 9): 7995, at(day, 91): 0}


@pytest.mark.parametrize(
    "row",
    [
        "2026-03-29 92 5",
        "2026-03-28 5 -1",
        "2026-03-28 5",
        "2026-03-28 x 5",
        "2026-03-28 0 9",
        "2026-02-30 1 1",
        "2026-03-28 5 1.5",
    ],
)
def test_refused_lines(tmp_path: Path, row: str) -> None:
    path = tmp_path / "log.txt"
    path.write_text(f"* log\n2026-03-28 0 9\n{row}\n")
    with pytest.raises(ValueError, match=r"^log\.txt line 3: "):
        read_levels(path)
