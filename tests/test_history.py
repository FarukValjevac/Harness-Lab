import re
from typing import Any
from xml.etree import ElementTree

import pytest
from test_rounds import CHANGE, MEASURE, RECIPE, approve, lab, steps

from harness import cli
from harness.history import as_table, chart, entries, round_up
from harness.improve import go_on, stop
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
        "written": kept,
        "version": based_on,
        "tried": {"name": version, "changed": f"Change | {version}\nand more."},
        "verdict": {"kept": kept, "reasons": [], "held_out": {"before": scores(before), "after": scores(after)}},
    }


ROUNDS = [
    record(1, "v001", "v002", True, (0.4, 0.01), (0.6, 0.012)),
    {
        "round": "r002",
        "version": "v002",
        "tried": None,
        "verdict": None,
        "written": False,
        "ended": "stopped by a person",
    },  # stopped before a version was tried
    record(3, "v002", "v003", False, (0.6, 0.012), (0.5, 0.031)),
    {
        "round": "r004",
        "version": "v002",
        "written": False,
        "tried": {"name": "v004", "changed": "A dearer model."},
        "verdict": {"kept": False, "reasons": ["it could not be measured"]},
    },
    {
        "round": "r005",
        "version": "v002",
        "tried": None,
        "verdict": None,
        "written": False,
        "ended": "nothing to propose: the failures | are chance",
    },
]


def test_the_table_has_every_version_tried_and_the_first_one() -> None:
    header, _, *rows = as_table(entries(ROUNDS)).splitlines()
    assert (
        header == "| Version | Round | Verdict | Passed | Judge (0 to 3) | Cost | Time | What changed, or why nothing |"
    )
    assert rows == [
        "| v001 | r001 | in use | 40% | – | $0.0100 | 2.0 min |  |",
        "| v002 | r001 | kept | 60% | – | $0.0120 | 2.0 min | Change \\| v002 and more. |",
        "| v003 | r003 | rolled back | 50% | – | $0.0310 | 2.0 min | Change \\| v003 and more. |",
        "| v004 | r004 | rolled back | – | – | – | – | A dearer model. |",
        "| v002 | r005 | nothing to propose | – | – | – | – | the failures \\| are chance |",
    ]


def test_the_chart_shows_pass_rate_and_cost_of_the_versions_that_were_measured() -> None:
    svg = chart(entries(ROUNDS))
    ElementTree.fromstring(svg)
    assert re.findall(r"<title>(.*?)</title>", svg) == [
        "v001, in use: 40%",
        "v002, kept: 60%",
        "v003, rolled back: 50%",
        "v001, in use: $0.0100",
        "v002, kept: $0.0120",
        "v003, rolled back: $0.0310",
    ]
    lines = re.findall(r'<line x1="([\d.]+)" y1="([\d.]+)" x2="[\d.]+" y2="([\d.]+)" stroke="#257de0"', svg)
    assert len(lines) == 2  # from v001 to v002, which stays in use
    (_, passed, better), (_, cheap, dearer) = [[float(value) for value in line] for line in lines]
    assert passed - better == pytest.approx(0.2 * 150)
    assert cheap - dearer == pytest.approx(0.002 / 0.05 * 150)  # the axis ends at $0.05
    fills = re.findall(r'<circle [^>]*fill="(#\w+)"[^>]*><title>', svg)
    assert fills == ["#257de0", "#257de0", "#ffffff"] * 2


def named(records: list[dict[str, Any]]) -> list[tuple[str, str]]:
    return [(entry.version, entry.verdict) for entry in entries(records)]


def test_a_version_that_was_kept_but_never_written_is_not_in_use() -> None:
    first = record(1, "v001", "v002", True, (0.4, 0.01), (0.6, 0.01)) | {"written": False}
    second = record(2, "v001", "v003", True, (0.4, 0.01), (0.7, 0.01))
    assert named([first, second]) == [
        ("v001", "in use"),
        ("v002", "kept, but not put to use"),
        ("v003", "kept"),
    ]
    assert [entry.in_use for entry in entries([first, second])] == [True, False, True]


def test_the_version_in_use_is_shown_again_when_its_scores_are_new() -> None:
    records = [
        record(1, "v001", "v002", True, (0.4, 0.01), (0.8, 0.01)),
        record(2, "v002 with changes by hand", "v003", True, (0.4, 0.01), (0.6, 0.01)),
    ]
    assert named(records)[2:] == [("v002 with changes by hand", "in use"), ("v003", "kept")]
    assert ">v002*<" in chart(entries(records))


def test_the_first_version_is_shown_even_if_the_first_one_tried_was_not_measured() -> None:
    unmeasured = ROUNDS[3] | {"round": "r001", "version": "v001"}
    stopped = unmeasured | {"round": "r002", "tried": {"name": "v005", "changed": "x"}, "verdict": None}
    later = record(3, "v001", "v006", True, (0.4, 0.01), (0.6, 0.01))
    assert named([unmeasured, stopped, later]) == [
        ("v004", "rolled back"),
        ("v005", "stopped"),
        ("v001", "in use"),
        ("v006", "kept"),
    ]


def test_a_history_of_rounds_without_a_proposal_still_works() -> None:
    found = entries([ROUNDS[-1]])
    assert named([ROUNDS[-1]]) == [("v002", "nothing to propose")]
    assert "<circle" not in chart(found).split("not in use")[1]


def test_a_chart_without_costs_still_works() -> None:
    svg = chart(entries([record(1, "v001", "v002 <b>", True, (0.4, None), (0.6, 0.01))]))
    ElementTree.fromstring(svg)
    assert "v002 &lt;b&gt;" in svg
    assert svg.count('stroke="#257de0" stroke-width="2" stroke-linecap') == 1  # no line from an unknown cost


@pytest.mark.parametrize(("value", "top"), [(0, 0.001), (0.012, 0.02), (0.05, 0.05), (0.31, 0.5), (7, 10), (130, 200)])
def test_an_axis_ends_at_a_plain_number(value: float, top: float) -> None:
    assert round_up(value) == pytest.approx(top)


def test_the_history_comes_from_the_records(
    lab: Lab, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "Lab", lambda: lab)
    assert cli.main(["improve", "--history"]) == 0
    assert "no version was tried yet" in capsys.readouterr().out
    round = steps(lab, CHANGE, MEASURE, RECIPE)
    go_on(round)
    approve(round)
    stop(round)
    assert cli.main(["improve", "--history"]) == 0
    out = capsys.readouterr().out
    assert "| v001 | r001 | in use | 60% |" in out and "| v002 | r001 | kept | 80% |" in out
    assert (lab.root / "results/rounds.svg").read_text() == chart(entries(lab.past()))
