import ast
import re
from datetime import date
from pathlib import Path

import pytest

from lumen.clock import Month
from lumen.closing import ClosedMonth, Cooperative, close_month
from lumen.files import read_battery, read_members
from lumen.flows import Flow
from tests.samples import MARCH, quiet_month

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
        assert not words & {"dusk", "dawn", "sun", "night", "gift", "band", "bands"} - {"gift"}, (
            name
        )
    assert "lumen.tariff" not in imports_of("files")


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
{member}
"""


def close(
    battery: str,
    use: dict[tuple[str, date, int], tuple[int, int]],
    tmp_path: Path,
    month: Month = MARCH,
) -> ClosedMonth:
    path = tmp_path / "coop.toml"
    path.write_text(COOP.format(battery=battery, member=""))
    members, balances = read_members(path)
    coop = Cooperative(members, *read_battery(path), balances)
    return close_month(coop, month, quiet_month(members, month, use))


@pytest.mark.parametrize(
    ("bands", "day", "slot", "charged"),
    [
        ('["sun", "dawn"]', date(2026, 3, 3), 23, False),
        ('["sun", "dawn"]', date(2026, 3, 3), 24, True),
        ('["sun", "dawn"]', date(2026, 3, 3), 63, True),
        ('["sun", "dawn"]', date(2026, 3, 3), 64, False),
        ('["sun"]', date(2026, 3, 15), 64, True),  # a Sunday has no dusk
        ('["dusk"]', date(2026, 3, 15), 64, False),
        ('["dawn"]', date(2026, 3, 29), 8, True),
        ('["dawn"]', date(2026, 3, 29), 12, False),
        ("[]", date(2026, 3, 3), 48, False),
    ],
)
def test_when_it_is_charged(
    tmp_path: Path, bands: str, day: date, slot: int, charged: bool
) -> None:
    closed = close(f"charge_in = {bands}", {("ada", day, slot): (1000, 0)}, tmp_path)
    given = sum(r.total(Flow.BATTERY_GIVEN) for r in closed.settled)
    sold = sum(r.total(Flow.GRID_SOLD) for r in closed.settled)
    assert (given, sold) == ((1000, 0) if charged else (0, 1000))
    assert closed.level == 5000 + (900 if charged else 0)


def test_the_gift_hour_is_a_band_too(tmp_path: Path) -> None:
    october, day = Month(2026, 10), date(2026, 10, 25)
    for bands, level in ('["night"]', 5900), ('["gift"]', 5900):
        slot = 11 if "night" in bands else 12
        assert (
            close(f"charge_in = {bands}", {("ada", day, slot): (1000, 0)}, tmp_path, october).level
            == level
        )
        assert (
            close(
                f"charge_in = {bands}", {("ada", day, 23 - slot): (1000, 0)}, tmp_path, october
            ).level
            == 5000
        )


def test_without_it_nothing_changes_and_taking_never_does(tmp_path: Path) -> None:
    assert close("", {("ada", date(2026, 3, 3), 1): (1000, 0)}, tmp_path).level == 5900
    assert close("charge_in = []", {("ada", date(2026, 3, 3), 1): (0, 700)}, tmp_path).level == 4300


@pytest.mark.parametrize("bands", ['["sun", "noon"]', '"sun"', "[1]", '["SUN"]'])
def test_what_is_refused(tmp_path: Path, bands: str) -> None:
    with pytest.raises(ValueError, match="noon|charge_in|1|SUN"):
        close(f"charge_in = {bands}", {}, tmp_path)


def test_the_documents_know_it() -> None:
    assert "charge_in" in (ROOT / "docs/files.md").read_text()
    assert re.search("band", (ROOT / "docs/rules-5-battery.md").read_text())
