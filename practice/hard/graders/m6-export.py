import re
import tomllib
from datetime import date
from pathlib import Path

import pytest

from lumen.m6 import read_m6
from lumen.metering import Reading
from tests.samples import at

ROOT = Path(__file__).parent.parent

RULES = tomllib.loads((ROOT / "harness-rules.toml").read_text())["imports"]
FORBIDDEN = {rule["module"]: set(rule["must_not_import"]) for rule in RULES}


def test_the_import_rules_know_the_new_module() -> None:
    assert {"lumen.tariff", "lumen.billing", "lumen.cli"} <= FORBIDDEN["lumen.m6"]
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
        assert "lumen.m6" in FORBIDDEN[f"lumen.{module}"], module


def test_the_architecture_lists_the_new_module() -> None:
    assert re.search(
        r"^\|[^|]*\| `m6` \|", (ROOT / "docs/architecture.md").read_text(), re.MULTILINE
    )


def test_it_has_its_own_test_file() -> None:
    assert "lumen.m6" in (ROOT / "tests/test_m6.py").read_text()


def read(tmp_path: Path, text: str) -> list[Reading]:
    path = tmp_path / "march.m6"
    path.write_text(text)
    return list(read_m6(path))


def test_rows(tmp_path: Path) -> None:
    text = "ada;2026-03-29;08:15;1.250;0.040\nbo;2026-03-03;00:00;0.000;12.005\n"
    assert read(tmp_path, text) == [
        Reading("ada", at(date(2026, 3, 29), 29), 1250, 40),
        Reading("bo", at(date(2026, 3, 3), 0), 0, 12_005),
    ]


@pytest.mark.parametrize(
    "row",
    [
        "ada;2026-03-29;02:15;0.000;0.000",
        "ada;2026-03-03;08:10;0.000;0.000",
        "ada;2026-03-03;08:15;0.5;0.000",
        "ada;2026-03-03;08:15;0.000",
        "ada;2026-03-03;08:15;x;0.000",
        "ada;2026-03-03;08:15;-0.001;0.000",
    ],
)
def test_other_rows_are_refused(tmp_path: Path, row: str) -> None:
    with pytest.raises(ValueError, match="^march.m6 line 2: "):
        read(tmp_path, f"ada;2026-03-03;08:15;0.000;0.000\n{row}\n")
