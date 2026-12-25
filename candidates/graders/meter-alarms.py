import re
import tomllib
from datetime import date
from pathlib import Path

import pytest

from lumen.alarms import outages

ROOT = Path(__file__).parent.parent

RULES = tomllib.loads((ROOT / "harness-rules.toml").read_text())["imports"]
FORBIDDEN = {rule["module"]: set(rule["must_not_import"]) for rule in RULES}


def test_the_import_rules_know_the_new_module() -> None:
    assert {"lumen.tariff", "lumen.billing", "lumen.cli"} <= FORBIDDEN["lumen.alarms"]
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
        assert "lumen.alarms" in FORBIDDEN[f"lumen.{module}"], module


def test_the_architecture_lists_the_new_module() -> None:
    assert re.search(
        r"^\|[^|]*\| `alarms` \|", (ROOT / "docs/architecture.md").read_text(), re.MULTILINE
    )


def test_it_has_its_own_test_file() -> None:
    assert "lumen.alarms" in (ROOT / "tests/test_alarms.py").read_text()


DAY = date(2026, 3, 3)


def read(tmp_path: Path, text: str, day: date = DAY) -> dict[str, int]:
    path = tmp_path / "alarms.log"
    path.write_text(text)
    return outages(path, day)


def test_the_slots_without_power(tmp_path: Path) -> None:
    text = (
        "ada 2026-03-03T08:14 POWER-OFF\nbo 2026-03-03T08:15 POWER-OFF\nada 2026-03-03T08:30 LID\nada 2026-03-03T08:31 POWER-ON\n"
        "bo 2026-03-03T08:30 POWER-ON\nada 2026-03-03T08:44 POWER-OFF\nada 2026-03-03T08:50 POWER-ON\ncleo 2026-03-04T08:00 POWER-OFF\n"
    )
    assert read(tmp_path, text) == {"ada": 4, "bo": 1}


def test_days_in_between(tmp_path: Path) -> None:
    text = "ada 2026-03-02T23:59 POWER-OFF\nada 2026-03-04T00:00 POWER-ON\n"
    assert [read(tmp_path, text, date(2026, 3, day)) for day in (1, 2, 3, 4)] == [
        {},
        {"ada": 1},
        {"ada": 96},
        {},
    ]
    assert read(tmp_path, "ada 2026-03-28T12:00 POWER-OFF\n", date(2026, 3, 29)) == {"ada": 92}
    assert read(
        tmp_path,
        "ada 2026-03-29T01:50 POWER-OFF\nada 2026-03-29T03:20 POWER-ON\n",
        date(2026, 3, 29),
    ) == {"ada": 3}


@pytest.mark.parametrize(
    "row",
    [
        "ada 2026-03-03 POWER-OFF",
        "ada",
        "ada 2026-03-33T08:00 LID",
        "ada 2026-03-03T08:00 NOISE",
        "ada 2026-03-03T08:00 POWER-ON now",
    ],
)
def test_other_lines_are_refused(tmp_path: Path, row: str) -> None:
    with pytest.raises(ValueError, match="^alarms.log line 2: "):
        read(tmp_path, f"ada 2026-03-03T08:00 LID\n{row}\n")
