import json
import re
from typing import Any
from xml.etree import ElementTree

import pytest
from test_rounds import lab

from harness import cli
from harness.history import as_table, chart, entries, round_up
from harness.rounds import Lab

__all__ = ["lab"]  # the fixture


def record(
    number: int, based_on: str, version: str, kept: bool, before: tuple[Any, ...], after: tuple[Any, ...]
) -> dict[str, Any]:
    """Of a round, as far as the history reads it, with pass rate and cost per task."""

    def scores(values: tuple[Any, ...]) -> dict[str, Any]:
        return {"pass_rate": values[0], "judge_score": None, "dollars_per_task": values[1], "minutes_per_task": 2.0}

    return {
        "round": f"r{number:03}",
        "version": based_on,
        "tried": {"name": version, "changed": f"Change | {version}\nand more."},
        "verdict": {"kept": kept, "reasons": [], "held_out": {"before": scores(before), "after": scores(after)}},
    }


ROUNDS = [
    record(1, "v001", "v002", True, (0.4, 0.01), (0.6, 0.012)),
    {"round": "r002", "version": "v002", "tried": None, "verdict": None},  # stopped before a version was tried
    record(3, "v002", "v003", False, (0.6, 0.012), (0.5, 0.031)),
    {
        "round": "r004",
        "version": "v002",
        "tried": {"name": "v004", "changed": "A dearer model."},
        "verdict": {"kept": False, "reasons": ["it could not be measured"]},
    },
]


def test_the_table_has_every_version_tried_and_the_first_one() -> None:
    header, _, *rows = as_table(entries(ROUNDS)).splitlines()
    assert header == "| Version | Round | Verdict | Passed | Judge (0 to 3) | Cost | Time | What changed |"
    assert rows == [
        "| v001 | r001 | start | 40% | – | $0.0100 | 2.0 min |  |",
        "| v002 | r001 | kept | 60% | – | $0.0120 | 2.0 min | Change \\| v002 and more. |",
        "| v003 | r003 | rolled back | 50% | – | $0.0310 | 2.0 min | Change \\| v003 and more. |",
        "| v004 | r004 | rolled back | – | – | – | – | A dearer model. |",
    ]


def test_the_chart_shows_pass_rate_and_cost_of_the_versions_that_were_measured() -> None:
    svg = chart(entries(ROUNDS))
    ElementTree.fromstring(svg)
    assert re.findall(r"<title>(.*?)</title>", svg) == [
        "v001, start: 40%",
        "v002, kept: 60%",
        "v003, rolled back: 50%",
        "v001, start: $0.0100",
        "v002, kept: $0.0120",
        "v003, rolled back: $0.0310",
    ]
    passed, cost = (points.split() for points in re.findall(r'points="(.*?)"', svg))
    assert len(passed) == len(cost) == 2  # the line follows the versions in use
    heights = [float(point.split(",")[1]) for point in passed]
    assert heights[0] - heights[1] == pytest.approx(0.2 * 150)


def test_a_chart_without_costs_still_works() -> None:
    svg = chart(entries([record(1, "v001", "v002 <b>", True, (0.4, None), (0.6, None))]))
    ElementTree.fromstring(svg)
    assert "v002 &lt;b&gt;" in svg


@pytest.mark.parametrize(("value", "top"), [(0, 0.01), (0.012, 0.02), (0.05, 0.05), (0.31, 0.5), (7, 10), (130, 200)])
def test_an_axis_ends_at_a_plain_number(value: float, top: float) -> None:
    assert round_up(value) == pytest.approx(top)


def test_the_history_comes_from_the_records(
    lab: Lab, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "Lab", lambda: lab)
    assert cli.main(["improve", "--history"]) == 0
    assert "no version was tried yet" in capsys.readouterr().out
    for found in ROUNDS:
        lab.write_record(found["round"], json.loads(json.dumps(found)))
    assert cli.main(["improve", "--history"]) == 0
    assert "| v003 | r003 | rolled back | 50% |" in capsys.readouterr().out
    assert (lab.root / "results/rounds.svg").read_text() == chart(entries(ROUNDS))
