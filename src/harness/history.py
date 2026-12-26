"""What the rounds of improvement tried: a table, and an SVG chart of what each version scored on the held-out tasks."""

from dataclasses import dataclass
from html import escape
from itertools import pairwise
from typing import Any

from harness.results import MEASURES, RULED
from harness.rounds import NOTHING_TO_PROPOSE

SURFACE, INK, MUTED, GRID, LINE = "#ffffff", "#191919", "#666666", "#e7e7e7", "#257de0"
WIDTH, PLOT_HEIGHT, LEFT, RIGHT = 720, 150, 70, 24
FIRST_PLOT, PLOT_STEP = 84, 216


@dataclass(frozen=True)
class Entry:
    """A version and its averages on the held-out tasks, by the names in `improve.toml`. Empty: it was not measured."""

    version: str
    round: str
    verdict: str
    scores: dict[str, float | None]
    in_use: bool
    changed: str = ""
    """What the version changed, or why a round had nothing to propose."""


def entries(records: list[dict[str, Any]]) -> list[Entry]:
    """Every version tried, and every round that had nothing to propose instead, in the order of the rounds.

    Before a version comes the version in use that it was compared with, unless its scores are there already.
    """
    found: list[Entry] = []
    used: dict[str, float | None] = {}
    for record in records:
        if not (tried := record["tried"]):
            if record["ended"].startswith(NOTHING_TO_PROPOSE):
                reason = record["ended"].removeprefix(f"{NOTHING_TO_PROPOSE}: ")
                found.append(Entry(record["version"], record["round"], NOTHING_TO_PROPOSE, {}, False, reason))
            continue
        verdict = record["verdict"] or {}
        held_out = verdict.get("held_out") or {"before": {}, "after": {}}  # the round could not afford to measure it
        if held_out["before"] and held_out["before"] != used:
            used = held_out["before"]
            found.append(Entry(record["version"], record["round"], "in use", used, True))
        outcome = "stopped" if not verdict else "kept" if verdict["kept"] else "rolled back"
        if verdict.get("kept") and not record["written"]:
            outcome = "kept, but not put to use"
        in_use = outcome == "kept"
        if in_use and record.get("level") == "code":  # it waits in a branch until somebody merges it
            outcome, in_use = "kept, as a pull request", False
        found.append(Entry(tried["name"], record["round"], outcome, held_out["after"], in_use, tried["changed"]))
        used = held_out["after"] if in_use else used
    return found


def shown(measure: str, value: float | None) -> str:
    return "–" if value is None else MEASURES[RULED[measure]].show(value)


def as_table(found: list[Entry]) -> str:
    titles = [MEASURES[measure].title for measure in RULED.values()]
    rows = [
        ["Version", "Round", "Verdict", *titles, "What changed, or why nothing"],
        ["---"] * (len(titles) + 4),
        *(
            [
                entry.version,
                entry.round,
                entry.verdict,
                *(shown(measure, entry.scores.get(measure)) for measure in RULED),
                " ".join(entry.changed.replace("|", "\\|").split()),
            ]
            for entry in found
        ),
    ]
    return "\n".join(f"| {' | '.join(row)} |" for row in rows)


def chart(found: list[Entry]) -> str:
    """Two plots, one above the other, because the measures have no scale in common."""
    known = [entry for entry in found if entry.scores]
    height = FIRST_PLOT + 2 * PLOT_STEP - 10
    dollars = max((entry.scores.get("dollars_per_task") or 0 for entry in known), default=0)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" width="{WIDTH}" height="{height}" '
        'font-family="system-ui, sans-serif" font-size="12" role="img" aria-labelledby="title">',
        '<title id="title">Held-out pass rate and cost of every version tried</title>',
        f'<rect width="{WIDTH}" height="{height}" fill="{SURFACE}"/>',
        _text(LEFT, 26, "Every version tried, on the held-out tasks", INK, 'font-size="16" font-weight="600"'),
        _dot(LEFT + 5, 45, kept=True) + _text(LEFT + 16, 49, "in use"),
        _dot(LEFT + 75, 45, kept=False) + _text(LEFT + 86, 49, "not in use"),
        *_plot(known, FIRST_PLOT, "Pass rate", "pass_rate", 1.0),
        *_plot(known, FIRST_PLOT + PLOT_STEP, "Cost per task", "dollars_per_task", round_up(dollars)),
        "</svg>",
    ]
    return "\n".join(parts) + "\n"


def round_up(value: float) -> float:
    """The next of 1, 2, 5, 10, 20 … and their fractions, so that the axis ends at a plain number."""
    step = 0.001  # less would show as nothing
    while True:
        for factor in (1, 2, 5):
            if value <= step * factor * (1 + 1e-9):
                return step * factor
        step *= 10


def _plot(known: list[Entry], top: int, title: str, measure: str, highest: float) -> list[str]:
    bottom = top + PLOT_HEIGHT

    def x(index: int) -> float:
        return LEFT + (WIDTH - LEFT - RIGHT) * (index + 0.5) / len(known)

    def y(value: float) -> float:
        return bottom - PLOT_HEIGHT * value / highest

    parts = [_text(LEFT, top - 10, title, INK, 'font-weight="600"')]
    for share in (0, 0.5, 1):
        height = y(share * highest)
        parts.append(f'<line x1="{LEFT}" y1="{height:g}" x2="{WIDTH - RIGHT}" y2="{height:g}" stroke="{GRID}"/>')
        parts.append(_text(LEFT - 8, height + 4, shown(measure, share * highest), MUTED, 'text-anchor="end"'))
    points = [(n, entry, value) for n, entry in enumerate(known) if (value := entry.scores.get(measure)) is not None]
    used = [(x(n), entry.scores.get(measure)) for n, entry in enumerate(known) if entry.in_use]
    for (left, was), (right, now) in pairwise(used):
        if was is not None and now is not None:  # else a gap: nobody knows what is between
            parts.append(
                f'<line x1="{left:.1f}" y1="{y(was):.1f}" x2="{right:.1f}" y2="{y(now):.1f}" stroke="{LINE}" '
                'stroke-width="2" stroke-linecap="round"/>'
            )
    for n, entry, value in points:
        parts.append(_dot(x(n), y(value), entry.in_use, f"{entry.version}, {entry.verdict}: {shown(measure, value)}"))
    if points:
        n, entry, value = points[-1]
        parts.append(_text(x(n), y(value) - 10, shown(measure, value), INK, 'text-anchor="middle"'))
    every = -(-len(known) // 12)  # more names than that would touch
    parts += [
        _text(x(n), bottom + 20, entry.version.replace(" with changes by hand", "*"), MUTED, 'text-anchor="middle"')
        for n, entry in enumerate(known)
        if n % every == 0
    ]
    return parts


def _dot(x: float, y: float, kept: bool, title: str = "") -> str:
    fill, ring = (LINE, SURFACE) if kept else (SURFACE, LINE)
    hover = f"<title>{escape(title)}</title>" if title else ""
    return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="{fill}" stroke="{ring}" stroke-width="2">{hover}</circle>'


def _text(x: float, y: float, text: str, color: str = MUTED, more: str = "") -> str:
    return f'<text x="{x:.1f}" y="{y:.1f}" fill="{color}" {more}>{escape(text)}</text>'
