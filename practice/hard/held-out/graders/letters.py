import ast
import re
import tomllib
from pathlib import Path

import pytest
from lumen.cli import main
from lumen.clock import Month
from lumen.closing import Cooperative, close_month
from lumen.letters import letter
from tests.samples import BATTERY, member, quiet_month

ROOT = Path(__file__).parent.parent

RULES = tomllib.loads((ROOT / "harness-rules.toml").read_text())["imports"]
FORBIDDEN = {rule["module"]: set(rule["must_not_import"]) for rule in RULES}


def test_the_import_rules_know_the_new_module() -> None:
    assert {"lumen.files", "lumen.cli"} <= FORBIDDEN["lumen.letters"]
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
        "closing",
        "files",
    ):
        assert "lumen.letters" in FORBIDDEN[f"lumen.{module}"], module


def test_the_architecture_lists_the_new_module() -> None:
    assert re.search(r"^\|[^|]*\| `letters` \|", (ROOT / "docs/architecture.md").read_text(), re.MULTILINE)


def test_it_has_its_own_test_file() -> None:
    assert "lumen.letters" in (ROOT / "tests/test_letters.py").read_text()


@pytest.mark.parametrize(
    ("carried", "month", "text"),
    [
        (665, Month(2026, 3), "Please pay 12.05 euros by 2026-04-15."),
        (-880, Month(2026, 12), "We pay you 3.40 euros by 2027-01-15."),
        (-330, Month(2026, 11), "Nothing is due now. 2.10 euros are carried over."),
        (-1140, Month(2026, 3), "Nothing is due now. A credit of 6.00 euros is carried over."),
        (-540, Month(2026, 3), "Nothing is due now."),
        (-540, Month(2026, 12), "Nothing is due now."),
    ],
)
def test_the_letter(carried: int, month: Month, text: str) -> None:
    coop = Cooperative([member("ada")], BATTERY, balances={"ada": carried})
    [bill] = close_month(coop, month, quiet_month([member("ada")], month, {})).bills
    assert letter(bill).strip("\n") == f"Dear Ada,\n\n{text}"


def test_only_report_turns_money_into_text() -> None:
    tree = ast.parse((ROOT / "src/lumen/letters.py").read_text())
    numbers = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)}
    assert 100 not in numbers


def test_the_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    coop, readings = tmp_path / "coop.toml", tmp_path / "readings.csv"
    entry = """[[members]]\nid = "{0}"\nname = "{1}"\nkind = "roof"\nbeams = 1\njoined = 2024-01-01\n"""
    coop.write_text(
        "[battery]\ncapacity_wh = 0\nlimit_wh = 0\nlevel_wh = 0\n"
        + entry.format("bo", "Bo Fell")
        + entry.format("ada", "Ada Quill")
    )
    rows = [f"{m},{day},0,0,0" for day in Month(2026, 3).days() for m in ("ada", "bo")]
    readings.write_text("\n".join(["member,day,slot,produced_wh,used_wh", *rows]) + "\n")
    assert main(["letters", str(coop), str(readings), "2026-03"]) == 0
    pay = "Please pay 5.40 euros by 2026-04-15."
    assert capsys.readouterr().out.split() == f"Dear Ada Quill, {pay} ---- Dear Bo Fell, {pay}".split()
    assert "lumen letters" in (ROOT / "docs/files.md").read_text()
