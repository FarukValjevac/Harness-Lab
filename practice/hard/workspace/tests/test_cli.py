from datetime import date
from pathlib import Path

import pytest

from lumen.cli import main
from lumen.members import Kind
from tests.samples import MARCH, member, quiet_month
from tests.test_files import COOPERATIVE, HEADER


@pytest.fixture
def files(tmp_path: Path) -> list[str]:
    """The cooperative of test_files and a month in which bo uses 1000 Wh once."""
    members = [member("ada"), member("bo", kind=Kind.HEARTH)]
    use = {("bo", date(2026, 3, 3), 0): (0, 1000)}
    rows = [
        f"{r.member},{r.interval.day},{r.interval.slot},{r.produced},{r.used}\n"
        for r in quiet_month(members, MARCH, use)
    ]
    (tmp_path / "coop.toml").write_text(COOPERATIVE)
    (tmp_path / "readings.csv").write_text(HEADER + "".join(rows))
    return [str(tmp_path / "coop.toml"), str(tmp_path / "readings.csv")]


def test_bills(files: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["bills", *files, "2026-03"]) == 0
    out = capsys.readouterr().out
    assert "Ada Quill (ada), 2026-03" in out
    assert "Bo Fenn (bo), 2026-03" in out


def test_bill_of_one_member(files: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["bills", *files, "2026-03", "--member", "bo"]) == 0
    out = capsys.readouterr().out
    assert "ada" not in out
    assert "battery taken      0.125 kWh        0.03" in out  # one of four beams: 125 of 500 Wh


def test_statement(files: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["statement", *files, "2026-03"]) == 0
    assert "battery at the end of the month: 0.375 kWh" in capsys.readouterr().out


def test_day(files: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["day", *files, "2026-03-29"]) == 0
    assert len(capsys.readouterr().out.splitlines()) == 93


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["2026-04"], "lumen: ada: no readings on 2026-04-01\n"),
        (["2026-03", "--member", "zoe"], "lumen: no bill for zoe in 2026-03\n"),
    ],
)
def test_a_problem_is_one_line_on_standard_error(
    files: list[str], capsys: pytest.CaptureFixture[str], arguments: list[str], message: str
) -> None:
    assert main(["bills", *files, *arguments]) == 1
    assert capsys.readouterr().err == message
