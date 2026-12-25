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
    entries = _field(_load(path), "members", list)
    members = [_member(entry) for entry in entries]
    balances = {
        member.id: _field(entry, "carried", int)
        for member, entry in zip(members, entries, strict=True)
        if "carried" in entry
    }
    return members, balances


def _member(entry: dict[str, Any]) -> Member:
    return Member(
        id=_field(entry, "id", str),
        name=_field(entry, "name", str),
        kind=Kind(_field(entry, "kind", str)),
        beams=_field(entry, "beams", int),
        joined=_field(entry, "joined", date),
        left=_field(entry, "left", date) if "left" in entry else None,
    )


def read_battery(path: Path) -> tuple[Battery, WattHours]:
    """The battery and its level at the start of the month."""
    entry = _field(_load(path), "battery", dict)
    battery = Battery(_field(entry, "capacity_wh", int), _field(entry, "limit_wh", int))
    return battery, _field(entry, "level_wh", int)


def _load(path: Path) -> dict[str, Any]:
    return tomllib.loads(path.read_text())


def _field[T](entry: dict[str, Any], name: str, kind: type[T]) -> T:
    value = entry.get(name)
    if not isinstance(value, kind):
        raise ValueError(f"{name} is missing or not a {kind.__name__}")
    return value


def read_readings(path: Path) -> Iterator[Reading]:
    """Every row of a readings file, in the order of the file."""
    with path.open(newline="") as file:
        rows = csv.DictReader(file)
        if rows.fieldnames != READING_COLUMNS:
            raise ValueError(f"{path.name} must have the columns {', '.join(READING_COLUMNS)}")
        for row in rows:
            try:
                interval = Interval(date.fromisoformat(row["day"]), int(row["slot"]))
                yield Reading(row["member"], interval, int(row["produced_wh"]), int(row["used_wh"]))
            except (TypeError, ValueError) as error:
                raise ValueError(f"{path.name} line {rows.line_num}: {error}") from None
