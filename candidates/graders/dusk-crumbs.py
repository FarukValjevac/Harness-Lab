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
    assert "lumen.metering" not in imports_of("tariff")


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
    ("day", "slot", "used", "given"),
    [
        (date(2026, 3, 3), 63, 91, 0),
        (date(2026, 3, 3), 64, 91, 9),
        (date(2026, 3, 3), 64, 99, 1),
        (date(2026, 3, 3), 64, 100, 0),
        (date(2026, 3, 3), 87, 95, 5),
        (date(2026, 3, 3), 88, 95, 0),
        (date(2026, 3, 3), 50, 90, 10),
        (date(2026, 3, 15), 64, 91, 0),  # a Sunday has no dusk
        (date(2026, 3, 31), 64, 91, 9),
    ],
)
def test_crumbs(tmp_path: Path, day: date, slot: int, used: int, given: int) -> None:
    closed = close("", {("ada", day, slot): (100, used)}, tmp_path)
    assert sum(r.total(Flow.BATTERY_GIVEN) for r in closed.settled) == given


def test_dusk_follows_the_clock_on_the_long_day(tmp_path: Path) -> None:
    october = Month(2026, 10)
    for day, slot, given in (date(2026, 10, 26), 64, 9), (date(2026, 10, 25), 68, 0):
        closed = close("", {("ada", day, slot): (100, 91)}, tmp_path, october)
        assert sum(r.total(Flow.BATTERY_GIVEN) for r in closed.settled) == given


def test_metering_still_works_it_out() -> None:
    assert (
        "net_of("
        not in (ROOT / "src/lumen/closing.py").read_text()
        + (ROOT / "src/lumen/settlement.py").read_text()
    )


def test_the_rulebook_says_it() -> None:
    text = (ROOT / "docs/rules-3-metering.md").read_text()
    [rule] = re.findall(r"\*\*R3\.6\*\*(.*?)(?=\n- \*\*R|\n#|\Z)", text, re.DOTALL)
    assert "dusk" in rule or re.search(r"\*\*R3\.7\*\*[^#]*dusk", text)
