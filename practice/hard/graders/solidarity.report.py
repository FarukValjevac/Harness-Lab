from datetime import date
from pathlib import Path

import pytest

from lumen.cli import main
from lumen.members import Kind
from tests.samples import MARCH, member, quiet_month

ROOT = Path(__file__).parent.parent
TABLE = "[[members]]\nid = '{0}'\nname = '{0}'\nkind = '{1}'\nbeams = 1\njoined = 2024-01-01\nsolidarity = {2}\n"


def test_solidarity(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    people = [
        ("zoe", "roof", 100),
        ("bo", "hearth", 0),
        ("ada", "roof", 50),
        ("eve", "roof", 0),
        ("dan", "hearth", 0),
    ]
    (tmp_path / "coop.toml").write_text(
        "[battery]\ncapacity_wh = 100\nlimit_wh = 10\nlevel_wh = 0\n[solidarity]\npot = 101\n"
        + "".join(TABLE.format(*person) for person in people)
    )
    members = [member(name, kind=Kind(kind)) for name, kind, _ in people]
    day = date(2026, 3, 3)
    use = {(name, day, 48): (10_000, 0) for name in ("ada", "eve", "zoe")} | {
        ("bo", day, 48): (0, 30_000)
    }
    rows = "".join(
        f"{r.member},{r.interval.day},{r.interval.slot},{r.produced},{r.used}\n"
        for r in quiet_month(members, MARCH, use)
    )
    (tmp_path / "readings.csv").write_text("member,day,slot,produced_wh,used_wh\n" + rows)
    assert (
        main(["solidarity", str(tmp_path / "coop.toml"), str(tmp_path / "readings.csv"), "2026-03"])
        == 0
    )
    assert capsys.readouterr().out.splitlines() == [
        "ada gives 0.45",
        "bo gets 0.51",
        "dan gets 0.50",
        "zoe gives 0.90",
        "pot: 1.01 to 1.35",
    ]


def test_the_command_is_documented() -> None:
    assert "lumen solidarity" in (ROOT / "docs/files.md").read_text()
