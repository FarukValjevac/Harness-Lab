import re
import tomllib
from datetime import date
from pathlib import Path

import pytest

from lumen.swaps import Swap, read_swaps

ROOT = Path(__file__).parent.parent

RULES = tomllib.loads((ROOT / "harness-rules.toml").read_text())["imports"]
FORBIDDEN = {rule["module"]: set(rule["must_not_import"]) for rule in RULES}


def test_the_import_rules_know_the_new_module() -> None:
    assert {"lumen.tariff", "lumen.billing", "lumen.cli"} <= FORBIDDEN["lumen.swaps"]
    for module in ("units", "clock", "flows", "sharing", "members", "metering", "battery"):
        assert "lumen.swaps" in FORBIDDEN[f"lumen.{module}"], module


def test_the_architecture_lists_the_new_module() -> None:
    assert re.search(
        r"^\|[^|]*\| `swaps` \|", (ROOT / "docs/architecture.md").read_text(), re.MULTILINE
    )


def test_it_has_its_own_test_file() -> None:
    assert "lumen.swaps" in (ROOT / "tests/test_swaps.py").read_text()


def test_the_sample() -> None:
    assert read_swaps(ROOT / "docs/samples/swaps.txt") == [
        Swap("bo", date(2026, 3, 4), 1_204_318, 0),
        Swap("ada", date(2026, 3, 17), 98_004, 12),
        Swap("cleo", date(2026, 3, 17), 3_550_100, 5),
        Swap("bo", date(2026, 3, 30), 21_000, 0),
    ]


@pytest.mark.parametrize(
    "row",
    [
        "ada 2026-03-32 5 0",
        "ada 2026-03-03 5",
        "ada 2026-03-03 -5 0",
        "ada 2026-03-03 5 -1",
        "ada 2026-03-03 5.0 0",
        "Ada 2026-03-03 5 0",
        "bo 2026-03-01 9 9",
        "ada 2026-03-03 5 0 1",
    ],
)
def test_refused_lines(tmp_path: Path, row: str) -> None:
    path = tmp_path / "list.txt"
    path.write_text(f"; March\nbo 2026-03-01 7 0\n{row}\n")
    with pytest.raises(ValueError, match="^list.txt line 3: "):
        read_swaps(path)
