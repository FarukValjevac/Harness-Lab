import re
from pathlib import Path

from lumen.tariff import LOSS_PRICE

DOCS = Path(__file__).parent.parent / "docs"


def test_the_new_price() -> None:
    assert LOSS_PRICE == 17


def test_the_rule_says_the_new_price() -> None:
    [rule] = re.findall(r"\*\*R6\.7\*\*[^\n]*", (DOCS / "rules-6-tariff.md").read_text())
    assert "17 cents" in rule and "15" not in rule


def test_the_worked_example_is_worked_out_again() -> None:
    text = (DOCS / "worked-example.md").read_text()
    rows = {
        cells[1].strip(): [cell.strip() for cell in cells[2:-1]]
        for line in text.splitlines()
        if len(cells := line.split("|")) > 3
    }
    assert [re.split(r"[:=] ?", cell)[-1].strip() for cell in rows["losses"]] == [
        "3",
        "1",
        "1",
        "5",
    ]
    assert not any("× 15 " in cell for cell in rows["losses"])
    assert rows["Sum of the lines"] == ["727", "415", "451"]
    assert rows["Balance"] == ["667", "565", "451"]
    assert rows["Due (R7.8)"] == ["667", "565", "0"]
    assert "1593" in text and "1526" in text and "1592" not in text and "1525" not in text
