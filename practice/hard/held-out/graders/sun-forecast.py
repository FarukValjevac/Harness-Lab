import re
import tomllib
from datetime import date
from pathlib import Path

import pytest

from lumen.clock import Month
from lumen.forecast import best_day, read_sunshine

ROOT = Path(__file__).parent.parent

RULES = tomllib.loads((ROOT / "harness-rules.toml").read_text())["imports"]
FORBIDDEN = {rule["module"]: set(rule["must_not_import"]) for rule in RULES}


def test_the_import_rules_know_the_new_module() -> None:
    assert {"lumen.tariff", "lumen.billing", "lumen.cli"} <= FORBIDDEN["lumen.forecast"]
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
        assert "lumen.forecast" in FORBIDDEN[f"lumen.{module}"], module


def test_the_architecture_lists_the_new_module() -> None:
    assert re.search(
        r"^\|[^|]*\| `forecast` \|", (ROOT / "docs/architecture.md").read_text(), re.MULTILINE
    )


def test_it_has_its_own_test_file() -> None:
    assert "lumen.forecast" in (ROOT / "tests/test_forecast.py").read_text()


def read(tmp_path: Path, text: str) -> dict[date, int]:
    path = tmp_path / "sun.txt"
    path.write_text(text)
    return read_sunshine(path)


def test_the_sample() -> None:
    found = read_sunshine(ROOT / "docs/samples/forecast.txt")
    assert found == {
        date(2026, 3, 1): 312,
        date(2026, 3, 2): 65,
        date(2026, 3, 3): 0,
        date(2026, 3, 4): 401,
        date(2026, 3, 5): 401,
    }
    assert best_day(found, Month(2026, 3)) == date(2026, 3, 4)


def test_the_most_a_day_has(tmp_path: Path) -> None:
    assert read(tmp_path, "2026-03-28 24:00\n2026-03-29 23:00\n2026-10-25 25:00\n") == {
        date(2026, 3, 28): 1440,
        date(2026, 3, 29): 1380,
        date(2026, 10, 25): 1500,
    }


@pytest.mark.parametrize(
    "row",
    [
        "2026-03-29 23:01",
        "2026-03-28 24:01",
        "2026-03-28 1:60",
        "2026-03-28",
        "2026-03-32 1:00",
        "2026-03-01 2:00",
        "2026-03-28 -1:00",
        "2026-03-28 x",
    ],
)
def test_refused_lines(tmp_path: Path, row: str) -> None:
    with pytest.raises(ValueError, match="^sun.txt line 3: "):
        read(tmp_path, f"# March\n2026-03-01 1:05\n{row}\n")


def test_a_month_without_a_forecast() -> None:
    with pytest.raises(ValueError, match="2026-04"):
        best_day({date(2026, 3, 1): 5}, Month(2026, 4))
