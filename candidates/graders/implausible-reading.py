import re
from datetime import date
from pathlib import Path

import pytest

from lumen.metering import MeterBook, Reading
from tests.samples import at, member

ROOT = Path(__file__).parent.parent
DAY = date(2026, 3, 4)


def book(produced: int, used: int) -> MeterBook:
    late = member("bo", joined=date(2026, 5, 1))
    return MeterBook([late], [Reading("bo", at(DAY, 7), produced, used)])


@pytest.mark.parametrize("amounts", [(25_001, 0), (0, 25_001), (90_000, 90_000)])
def test_absurd_amounts_are_refused(amounts: tuple[int, int]) -> None:
    with pytest.raises(ValueError, match=r"^bo: ") as error:
        book(*amounts)
    assert "2026-03-04" in str(error.value)


def test_the_limit_itself_is_fine() -> None:
    book(25_000, 25_000)


def test_the_rulebook_has_the_rule() -> None:
    text = (ROOT / "docs/rules-3-metering.md").read_text()
    rules = dict(re.findall(r"\*\*(R3\.\d+)\*\*(.*?)(?=\n- \*\*R|\n#|\Z)", text, re.DOTALL))
    new = [rule for rule, body in rules.items() if re.search("25[ ,.]?000", body)]
    assert new
    quoted = [rule for rule in new if rule in (ROOT / "src/lumen/metering.py").read_text()]
    assert [rule for rule in quoted if rule in (ROOT / "tests/test_metering.py").read_text()]
    assert "25" in (ROOT / "tests/test_metering.py").read_text().replace("2025", "")
