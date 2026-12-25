from pathlib import Path

import pytest
from lumen.cli import main
from lumen.files import read_pot
from lumen.members import Kind
from tests.samples import MARCH, member, quiet_month

ROOT = Path(__file__).parent.parent
COOP = """
[battery]
capacity_wh = 100
limit_wh = 10
level_wh = 0
[[members]]
id = "bo"
name = "Bo"
kind = "{}"
beams = 1
joined = 2024-01-01
"""


@pytest.mark.parametrize(("table", "pot"), [("", 0), ("[solidarity]\npot = 1205\n", 1205)])
def test_read_pot(tmp_path: Path, table: str, pot: int) -> None:
    (tmp_path / "coop.toml").write_text(COOP.format("roof") + table)
    assert read_pot(tmp_path / "coop.toml") == pot


@pytest.mark.parametrize(
    "table",
    [
        "[solidarity]\n",
        "[solidarity]\npot = 1.5\n",
        "[solidarity]\npot = true\n",
        "[[solidarity]]\npot = 5\n",
    ],
)
def test_wrong_tables(tmp_path: Path, table: str) -> None:
    (tmp_path / "coop.toml").write_text(COOP.format("roof") + table)
    with pytest.raises(ValueError, match=r"pot|solidarity"):
        read_pot(tmp_path / "coop.toml")


def run(tmp_path: Path, command: str, kind: Kind, pot: int) -> int:
    (tmp_path / "coop.toml").write_text(COOP.format(kind) + f"[solidarity]\npot = {pot}\n")
    rows = "".join(
        f"{r.member},{r.interval.day},{r.interval.slot},0,0\n"
        for r in quiet_month([member("bo", kind=kind)], MARCH, {})
    )
    (tmp_path / "readings.csv").write_text("member,day,slot,produced_wh,used_wh\n" + rows)
    return main([command, str(tmp_path / "coop.toml"), str(tmp_path / "readings.csv"), "2026-03"])


def test_the_commands_use_it(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(tmp_path, "bills", Kind.HEARTH, 1205) == 0
    assert "support                           -12.05\n" in capsys.readouterr().out
    assert run(tmp_path, "statement", Kind.ROOF, 1205) == 0
    assert capsys.readouterr().out.endswith("\nsolidarity pot at the end of the month: 12.05\n")
    assert run(tmp_path, "statement", Kind.HEARTH, -5) == 1
    assert capsys.readouterr().err.startswith("lumen: ")


def test_the_documents() -> None:
    assert "[solidarity]" in (ROOT / "docs/files.md").read_text()
