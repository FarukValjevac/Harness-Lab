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
    assert not imports_of("files") & {
        "lumen.billing",
        "lumen.closing",
        "lumen.tariff",
        "lumen.report",
    }
    assert not imports_of("billing") & {"lumen.files", "lumen.closing"}
    assert not imports_of("closing") & {"lumen.files"}


def due(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], table: str, carried: int, left: str = ""
) -> str:
    (tmp_path / "coop.toml").write_text(
        f"{table}\n[battery]\ncapacity_wh = 0\nlimit_wh = 0\nlevel_wh = 0\n"
        '[[members]]\nid = "ada"\nname = "Ada"\nkind = "roof"\nbeams = 1\njoined = 2024-01-01\n'
        f"carried = {carried}\n{left}\n"
    )
    month = quiet_month([member("ada", left=date(2026, 3, 31) if left else None)], MARCH, {})
    rows = "".join(f"ada,{r.interval.day},{r.interval.slot},0,0\n" for r in month)
    (tmp_path / "readings.csv").write_text("member,day,slot,produced_wh,used_wh\n" + rows)
    code = main(["bills", str(tmp_path / "coop.toml"), str(tmp_path / "readings.csv"), "2026-03"])
    out, err = capsys.readouterr()
    if code:
        return err
    return next(line.split()[-1] for line in out.splitlines() if line.startswith("due"))


@pytest.mark.parametrize(
    ("table", "carried", "expected"),
    [
        ("", 0, "5.40"),
        ("", -41, "0.00"),
        ("[billing]", 0, "5.40"),
        ("[billing]\ncollect_from = 800", 259, "0.00"),
        ("[billing]\ncollect_from = 800", 260, "8.00"),
        ("[billing]\ncollect_from = 0", -540, "0.00"),
        ("[billing]\ncollect_from = 0", -539, "0.01"),
        ("[billing]\ncollect_from = 0", -541, "0.00"),
    ],
)
def test_what_is_collected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], table: str, carried: int, expected: str
) -> None:
    assert due(tmp_path, capsys, table, carried) == expected


def test_a_leaving_member_still_pays_everything(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert due(tmp_path, capsys, "[billing]\ncollect_from = 900", 0, "left = 2026-03-31") == "5.40"


@pytest.mark.parametrize("amount", ["-1", "4.5", '"800"', "true"])
def test_a_wrong_amount_is_one_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], amount: str
) -> None:
    text = due(tmp_path, capsys, f"[billing]\ncollect_from = {amount}", 0)
    assert re.fullmatch(r"lumen: (?=[a-z]).*collect.*\n", text)


def test_the_documents_know_the_amount() -> None:
    assert "collect_from" in (ROOT / "docs/files.md").read_text()
    [rule] = re.findall(
        r"\*\*R7\.8\*\*(.*?)\n- \*\*", (ROOT / "docs/rules-7-billing.md").read_text(), re.DOTALL
    )
    assert (
        not rule.strip().startswith(
            "A balance of 500 cents or more is **due**, and 0 is carried over. A smaller balance, credits included, is\n  not collected or paid out: the bill says 0 due and carries the whole balance over to the next month."
        )
        or len(rule) > 260
    )
