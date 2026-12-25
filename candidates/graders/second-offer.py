import re
from datetime import date
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from lumen.battery import Battery
from lumen.flows import Flow
from lumen.metering import Net
from lumen.settlement import settle_interval
from tests.samples import at, member

ROOT = Path(__file__).parent.parent
PEOPLE = st.lists(st.tuples(st.integers(1, 20), st.integers(0, 400)), min_size=1, max_size=5)


def expected(offer: int, people: list[tuple[int, int]]) -> list[int]:
    taken = [0] * len(people)
    turn = list(range(len(people)))
    while turn:
        beams, left = sum(people[i][0] for i in turn), offer - sum(taken)
        gets = {i: min(left * people[i][0] // beams, people[i][1] - taken[i]) for i in turn}
        for i, wh in gets.items():
            taken[i] += wh
        turn = [i for i in range(len(people)) if taken[i] < people[i][1]]
        if not any(gets.values()):
            break
    return taken


@given(PEOPLE, st.integers(0, 900), st.integers(0, 600))
def test_all_rounds(people: list[tuple[int, int]], level: int, limit: int) -> None:
    members = [member(f"m{i}", beams) for i, (beams, _) in enumerate(people)]
    nets = {f"m{i}": Net(need=need) for i, (_, need) in enumerate(people)}
    result = settle_interval(at(date(2026, 3, 3)), members, nets, Battery(1000, limit), level)
    taken = [result.flows[m.id][Flow.BATTERY_TAKEN] for m in members]
    assert taken == expected(min(level, limit), people)
    assert result.level_after == level - sum(taken)
    assert sum(result.accounts().values()) == 0


def rule(number: str) -> str:
    text = (ROOT / "docs/rules-5-battery.md").read_text()
    return text.split(f"**{number}**")[1].split("- **R")[0]


def test_the_rulebook() -> None:
    assert "not passed on" not in rule("R5.6")
    assert "again" in rule("R5.6") or "round" in rule("R5.6")


def test_the_worked_example_is_worked_out_again() -> None:
    text = (ROOT / "docs/worked-example.md").read_text()
    rows = {
        cells[1].strip(): [c.strip() for c in cells[2:-1]]
        for line in text.splitlines()
        if len(cells := line.split("|")) > 3
    }
    assert [re.split(r"[:=] ?", cell)[-1].strip() for cell in rows["battery taken"]] == [
        "21",
        "11",
        "12",
        "44",
    ]
    assert [re.split(r"[:=] ?", cell)[-1].strip() for cell in rows["grid bought"]] == [
        "6",
        "29",
        "27",
        "62",
    ]
    assert rows["Sum of the lines"] == ["726", "413", "451"]
    assert rows["Balance"] == ["666", "563", "451"]
    assert rows["Due (R7.8)"] == ["666", "563", "0"]
    assert "1590" in text and "1529" in text and "1592" not in text and "1525" not in text
