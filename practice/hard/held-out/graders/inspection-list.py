import re
import tomllib
from datetime import date
from pathlib import Path

import pytest
from lumen.inspections import last_inspections

ROOT = Path(__file__).parent.parent

RULES = tomllib.loads((ROOT / "harness-rules.toml").read_text())["imports"]
FORBIDDEN = {rule["module"]: set(rule["must_not_import"]) for rule in RULES}


def test_the_import_rules_know_the_new_module() -> None:
    assert {"lumen.report", "lumen.cli"} <= FORBIDDEN["lumen.inspections"]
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
        assert "lumen.inspections" in FORBIDDEN[f"lumen.{module}"], module


def test_the_architecture_lists_the_new_module() -> None:
    assert re.search(r"^\|[^|]*\| `inspections` \|", (ROOT / "docs/architecture.md").read_text(), re.MULTILINE)


def test_it_has_its_own_test_file() -> None:
    assert "lumen.inspections" in (ROOT / "tests/test_inspections.py").read_text()


def test_the_sample() -> None:
    found = last_inspections(ROOT / "docs/samples/inspections.txt")
    assert found == {"ada": date(2026, 4, 2), "bo": date(2025, 11, 30), "cleo": date(2026, 4, 2)}
    assert list(found) == ["ada", "bo", "cleo"]


@pytest.mark.parametrize(
    "row",
    [
        "ada",
        "Ada 2026-04-02",
        "a-b 2026-04-02",
        "ada 2026-04-31",
        "bo 2026-04-01",
        "ada 2026-04-02 x",
    ],
)
def test_refused_lines(tmp_path: Path, row: str) -> None:
    path = tmp_path / "list.txt"
    path.write_text(f"// list\nbo 2026-04-01\n{row}\n")
    with pytest.raises(ValueError, match=r"^list\.txt line 3: "):
        last_inspections(path)


def test_an_older_day_may_not_be_there_twice_either(tmp_path: Path) -> None:
    path = tmp_path / "list.txt"
    path.write_text("bo 2026-03-01\nbo 2026-04-01\nbo 2026-03-01\n")
    with pytest.raises(ValueError, match=r"^list\.txt line 3: "):
        last_inspections(path)
