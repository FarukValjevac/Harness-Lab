import re
from datetime import date
from pathlib import Path

import pytest

from lumen.billing import Line
from lumen.closing import Cooperative, close_month
from lumen.files import read_members
from lumen.members import Kind
from lumen.tariff import fee_per_third
from tests.samples import BATTERY, MARCH, member, quiet_month

ROOT = Path(__file__).parent.parent
BARN = Kind("barn")


def test_a_barn_is_billed_with_its_own_fee() -> None:
    members = [member("ada"), member("silo", 5, BARN)]
    use = {("silo", date(2026, 3, 3), 48): (2000, 0), ("ada", date(2026, 3, 3), 48): (0, 1000)}
    closed = close_month(Cooperative(members, BATTERY), MARCH, quiet_month(members, MARCH, use))
    assert closed.bills[1].lines[Line.FEE] == 810
    assert closed.bills[1].lines[Line.POOL_GIVEN] == -9
    assert fee_per_third(BARN, 1) == 150


def test_too_many_beams_are_refused_where_they_are_first_seen() -> None:
    with pytest.raises(ValueError, match=r"^silo: .*\b5\b"):
        member("silo", 6, BARN)
    assert member("ada", 20).beams == 20


def test_a_file_names_a_barn(tmp_path: Path) -> None:
    path = tmp_path / "coop.toml"
    row = (
        '[[members]]\nid = "silo"\nname = "Silo"\nkind = "barn"\nbeams = {}\njoined = 2025-01-01\n'
    )
    path.write_text(row.format(5))
    assert read_members(path)[0][0].kind is BARN
    path.write_text(row.format(6))
    with pytest.raises(ValueError, match="^silo: "):
        read_members(path)


@pytest.mark.parametrize(
    ("file", "rule", "words"),
    [
        ("rules-2-members.md", "R2.1", ["barn"]),
        ("rules-2-members.md", "R2.2", ["barn", "5"]),
        ("rules-6-tariff.md", "R6.8", ["barn", "120"]),
    ],
)
def test_the_rulebook_has_the_new_kind(file: str, rule: str, words: list[str]) -> None:
    text = (ROOT / "docs" / file).read_text()
    [body] = re.findall(rf"\*\*{re.escape(rule)}\*\*(.*?)(?=\n- \*\*R|\n#|\Z)", text, re.DOTALL)
    assert all(word in body for word in words)


def test_the_file_format_names_the_new_kind() -> None:
    assert "barn" in (ROOT / "docs/files.md").read_text()


@pytest.mark.parametrize("name", ["test_members.py", "test_tariff.py"])
def test_each_changed_module_has_a_test_for_it(name: str) -> None:
    assert re.search("barn", (ROOT / "tests" / name).read_text(), re.IGNORECASE)
