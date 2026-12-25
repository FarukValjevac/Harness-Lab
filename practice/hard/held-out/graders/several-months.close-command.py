from pathlib import Path

import pytest

from lumen.cli import main
from lumen.clock import Month
from tests.samples import member, quiet_month

ROOT = Path(__file__).parent.parent
COOP = """
[battery]
capacity_wh = 10000
limit_wh = 1500
level_wh = 500
[[members]]
id = "bo"
name = "Bo"
kind = "roof"
beams = 1
joined = 2024-01-01
[[members]]
id = "ada"
name = "Ada"
kind = "roof"
beams = 2
joined = 2024-01-01
left = 2026-05-31
carried = -700
[[members]]
id = "cleo"
name = "Cleo"
kind = "roof"
beams = 2
joined = 2026-04-30
carried = 7
"""


@pytest.fixture
def files(tmp_path: Path) -> list[str]:
    members = [member("ada"), member("bo"), member("cleo")]
    rows = ["member,day,slot,produced_wh,used_wh"]
    for month in Month(2026, 3), Month(2026, 4), Month(2026, 5):
        use = {("ada", month.days()[-1], 50): (1400, 0), ("bo", month.days()[-1], 90): (0, 3000)}
        rows += [
            f"{r.member},{r.interval.day},{r.interval.slot},{r.produced},{r.used}"
            for r in quiet_month(members, month, use)
        ]
    (tmp_path / "coop.toml").write_text(COOP)
    (tmp_path / "readings.csv").write_text("\n".join(rows) + "\n")
    return [str(tmp_path / "coop.toml"), str(tmp_path / "readings.csv")]


def test_the_written_file_goes_on(
    files: list[str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    after = tmp_path / "may.toml"
    assert main(["close", *files, "2026-03", "2026-04", "--next", str(after)]) == 0
    first = capsys.readouterr().out
    assert (
        first.count(", 2026-03 to 2026-04\n") == 2
        and "\n\nBo (bo)" in first
        and first.startswith("Ada (ada)")
    )
    assert main(["bills", str(after), files[1], "2026-05"]) == 0
    may = capsys.readouterr().out
    assert may.count("2026-05") == 3
    assert main(["close", *files, "2026-03", "2026-05"]) == 0
    whole = capsys.readouterr().out
    ends = [
        line.split()[-1] for line in may.splitlines() if line.startswith("carried to next month")
    ]
    assert [
        line.split()[-1] for line in whole.splitlines() if line.startswith("carried at the end")
    ] == ends
    assert "Cleo (cleo), 2026-05 to 2026-05" in whole and "0.07" in whole


def test_an_existing_file_stays(
    files: list[str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    after = tmp_path / "next.toml"
    after.write_text("mine")
    assert main(["close", *files, "2026-03", "2026-03", "--next", str(after)]) == 1
    found = capsys.readouterr()
    assert after.read_text() == "mine" and found.out == ""
    assert found.err.startswith("lumen: ") and found.err.count("\n") == 1
    assert (
        main(["close", *files, "2026-04", "2026-03", "--next", str(tmp_path / "other.toml")]) == 1
    )
    assert not (tmp_path / "other.toml").exists()


def test_the_command_is_documented() -> None:
    assert "lumen close" in (ROOT / "docs/files.md").read_text()
