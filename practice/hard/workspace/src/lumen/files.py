"""Read the cooperative (TOML) and the readings (CSV) from files; docs/files.md describes both."""

import csv
import tomllib
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

from lumen.battery import Battery
from lumen.clock import Interval
from lumen.members import Kind, Member
from lumen.metering import Reading
from lumen.units import Cents, WattHours

READING_COLUMNS = ["member", "day", "slot", "produced_wh", "used_wh"]


def read_members(path: Path) -> tuple[list[Member], dict[str, Cents]]:
    """The members and the balances their last bills carried over."""
    members: list[Member] = []
    balances: dict[str, Cents] = {}
    for number, entry in enumerate(_field(_load(path), "members", list), start=1):
        if not isinstance(entry, dict):
            raise ValueError(f"member {number} is not a table")
        member = _member(entry, str(entry.get("id", f"member {number}")))
        members.append(member)
        if "carried" in entry:
            balances[member.id] = _field(entry, "carried", int, f"{member.id}: ")
    return members, balances


def _member(entry: dict[str, Any], who: str) -> Member:
    of = f"{who}: "
    kind = _field(entry, "kind", str, of)
    if kind not in list(Kind):
        raise ValueError(f"{who}: kind must be {' or '.join(Kind)}, not {kind!r}")
    return Member(
        id=_field(entry, "id", str, of),
        name=_field(entry, "name", str, of),
        kind=Kind(kind),
        beams=_field(entry, "beams", int, of),
        joined=_field(entry, "joined", date, of),
        left=_field(entry, "left", date, of) if "left" in entry else None,
    )


def read_battery(path: Path) -> tuple[Battery, WattHours]:
    """The battery and its level at the start of the month."""
    entry = _field(_load(path), "battery", dict)
    battery = Battery(_field(entry, "capacity_wh", int), _field(entry, "limit_wh", int))
    return battery, _field(entry, "level_wh", int)


def _load(path: Path) -> dict[str, Any]:
    return tomllib.loads(path.read_text())


def _field[T](entry: dict[str, Any], name: str, kind: type[T], prefix: str = "") -> T:
    value = entry.get(name)
    if type(value) is not kind:  # a TOML date with a time is a `date` too, and `true` an `int`
        raise ValueError(f"{prefix}{name} is missing or not of type {kind.__name__}")
    return value


def read_readings(path: Path) -> Iterator[Reading]:
    """Every row of a readings file, in the order of the file."""
    with path.open(newline="") as file:
        rows = csv.DictReader(file)
        if rows.fieldnames != READING_COLUMNS:
            raise ValueError(f"{path.name} must have the columns {', '.join(READING_COLUMNS)}")
        try:
            for row in rows:
                interval = Interval(date.fromisoformat(row["day"]), int(row["slot"]))
                yield Reading(row["member"], interval, int(row["produced_wh"]), int(row["used_wh"]))
        except (TypeError, ValueError, csv.Error) as error:
            raise ValueError(f"{path.name} line {rows.line_num}: {error}") from None
