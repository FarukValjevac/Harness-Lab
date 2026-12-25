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
    assert not imports_of("metering") & {"lumen.settlement", "lumen.closing", "lumen.battery"}
    assert not imports_of("billing") & {"lumen.battery", "lumen.metering"}


def test_the_new_column(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    row = '[[members]]\nid = "{}"\nname = "X"\nkind = "roof"\nbeams = 1\njoined = {}\n'
    (tmp_path / "coop.toml").write_text(
        "[battery]\ncapacity_wh = 100\nlimit_wh = 10\nlevel_wh = 0\n"
        + row.format("ada", "2024-01-01")
        + row.format("bo", "2024-01-01")
        + row.format("cleo", "2026-03-03")
    )
    missing = {("ada", 0), ("ada", 7), ("bo", 7), ("bo", 8), ("cleo", 9)}
    day = date(2026, 3, 3)
    month = quiet_month([member(id) for id in ("ada", "bo", "cleo")], MARCH, {})
    rows = "".join(
        f"{r.member},{r.interval.day},{r.interval.slot},{r.produced},{r.used}\n"
        for r in month
        if r.interval.day != day or (r.member, r.interval.slot) not in missing
    )
    (tmp_path / "readings.csv").write_text("member,day,slot,produced_wh,used_wh\n" + rows)
    files = [str(tmp_path / "coop.toml"), str(tmp_path / "readings.csv")]
    assert main(["day", *files, "2026-03-03"]) == 0
    head, *lines = [line.split() for line in capsys.readouterr().out.splitlines()]
    assert head[-3:] == ["lost", "level", "filled"]
    # cleo joins on that day and is not active yet
    assert [line[-1] for line in lines] == ["1", *["0"] * 6, "2", "1", *["0"] * 87]


def test_the_document_names_the_column() -> None:
    assert (
        "filled" in (ROOT / "docs/files.md").read_text()
        or "missing" in (ROOT / "docs/files.md").read_text().split("## Commands")[1]
    )
