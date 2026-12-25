import ast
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
    assert not imports_of("report") & {
        "lumen.battery",
        "lumen.closing",
        "lumen.metering",
        "lumen.files",
    }
    assert not imports_of("statement") & {"lumen.battery", "lumen.settlement", "lumen.closing"}
    assert not imports_of("billing") & {"lumen.battery", "lumen.metering"}
    for module in ("report", "statement", "closing", "billing", "cli", "battery"):
        tree = ast.parse((ROOT / f"src/lumen/{module}.py").read_text())
        assert not any(isinstance(n, ast.Div) for n in ast.walk(tree)), "integers only"


@pytest.mark.parametrize(
    ("capacity", "level", "used", "last"),
    [
        (10_000, 500, 125, "0.375 kWh (3%)"),
        (10_000, 10_000, 0, "10.000 kWh (100%)"),
        (10_000, 9_999, 0, "9.999 kWh (99%)"),
        (3, 2, 0, "0.002 kWh (66%)"),
        (10_000, 0, 0, "0.000 kWh (0%)"),
        (0, 0, 100, "0.000 kWh"),
    ],
)
def test_the_last_line(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    capacity: int,
    level: int,
    used: int,
    last: str,
) -> None:
    (tmp_path / "coop.toml").write_text(
        f"[battery]\ncapacity_wh = {capacity}\nlimit_wh = 1500\nlevel_wh = {level}\n"
        '[[members]]\nid = "ada"\nname = "Ada"\nkind = "roof"\nbeams = 1\njoined = 2024-01-01\n'
    )
    month = quiet_month([member("ada")], MARCH, {("ada", date(2026, 3, 3), 0): (0, used)})
    rows = "".join(f"ada,{r.interval.day},{r.interval.slot},{r.produced},{r.used}\n" for r in month)
    (tmp_path / "readings.csv").write_text("member,day,slot,produced_wh,used_wh\n" + rows)
    files = [str(tmp_path / "coop.toml"), str(tmp_path / "readings.csv")]
    assert main(["statement", *files, "2026-03"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == f"battery at the end of the month: {last}"
