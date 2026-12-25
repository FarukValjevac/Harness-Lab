import ast
import re
from datetime import date
from pathlib import Path

import pytest
from lumen.cli import main
from tests.samples import MARCH, member, quiet_month

ROOT = Path(__file__).parent.parent


def imports_of(module: str) -> set[str]:
    tree = ast.parse((ROOT / f"src/lumen/{module}.py").read_text())
    found = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    return found | {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}


def test_the_layers_stay_apart() -> None:
    for name in ("clock", "members", "metering", "battery", "settlement"):
        assert not imports_of(name) & {"lumen.tariff", "lumen.billing", "lumen.closing"}, name
        tree = ast.parse((ROOT / f"src/lumen/{name}.py").read_text())
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {
            n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
        }
        names |= {n.arg for n in ast.walk(tree) if isinstance(n, ast.arg | ast.keyword) and n.arg}
        values = {str(n.value) for n in ast.walk(tree) if isinstance(n, ast.Constant)}
        words = {word for text in names for word in text.lower().split("_")} | values
        assert not words & {"dusk", "dawn", "sun", "night", "gift", "band", "bands"} - {"gift"}, name


COOP = """
[battery]
capacity_wh = 10000
limit_wh = 1500
level_wh = 5000
{battery}
[[members]]
id = "ada"
name = "Ada"
kind = "roof"
beams = 1
joined = 2024-01-01
"""


def bills(tmp_path: Path, battery: str, day: date, slot: int) -> int:
    """Print the bill of a month in which ada uses 900 Wh in one slot. Returns the exit code."""
    (tmp_path / "coop.toml").write_text(COOP.format(battery=battery))
    rows = "".join(
        f"{r.member},{r.interval.day},{r.interval.slot},{r.produced},{r.used}\n"
        for r in quiet_month([member("ada")], MARCH, {("ada", day, slot): (0, 900)})
    )
    (tmp_path / "readings.csv").write_text("member,day,slot,produced_wh,used_wh\n" + rows)
    return main(["bills", str(tmp_path / "coop.toml"), str(tmp_path / "readings.csv"), "2026-03"])


@pytest.mark.parametrize(
    ("reserve", "day", "slot", "expected"),
    [
        (4500, date(2026, 3, 3), 20, 500),
        (4500, date(2026, 3, 3), 63, 500),
        (4500, date(2026, 3, 3), 64, 900),
        (4500, date(2026, 3, 3), 87, 900),
        (4500, date(2026, 3, 3), 88, 500),
        (4500, date(2026, 3, 15), 70, 500),  # a Sunday has no dusk
        (4500, date(2026, 3, 29), 60, 500),
        (6000, date(2026, 3, 3), 20, 0),
        (6000, date(2026, 3, 3), 70, 900),
        (0, date(2026, 3, 3), 20, 900),
    ],
)
def test_what_the_battery_offers(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], reserve: int, day: date, slot: int, expected: int
) -> None:
    assert bills(tmp_path, f"reserve_wh = {reserve}", day, slot) == 0
    assert f"battery taken      0.{expected:03} kWh" in capsys.readouterr().out


def test_without_a_reserve_nothing_changes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert bills(tmp_path, "", date(2026, 3, 3), 20) == 0
    assert "battery taken      0.900 kWh" in capsys.readouterr().out


@pytest.mark.parametrize("reserve", [-1, 10_001])
def test_an_impossible_reserve_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str], reserve: int) -> None:
    assert bills(tmp_path, f"reserve_wh = {reserve}", date(2026, 3, 3), 20) == 1
    assert capsys.readouterr().err.startswith("lumen: ")


def test_the_documents_know_the_reserve() -> None:
    assert "reserve_wh" in (ROOT / "docs/files.md").read_text()
    assert re.search("reserve", (ROOT / "docs/rules-5-battery.md").read_text(), re.IGNORECASE)
