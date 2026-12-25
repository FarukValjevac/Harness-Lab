"""Command line: `python -m lumen <command> COOPERATIVE.toml READINGS.csv YYYY-MM`."""

import argparse
import sys
from datetime import date
from pathlib import Path

from lumen.clock import Month
from lumen.closing import ClosedMonth, Cooperative, close_month
from lumen.files import read_battery, read_members, read_readings
from lumen.report import bill_text, day_text, statement_text


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lumen", description="Close a month of Lumen Collective.")
    files = argparse.ArgumentParser(add_help=False)
    files.add_argument("cooperative", type=Path, help="members and battery, a TOML file")
    files.add_argument("readings", type=Path, help="the month's meter readings, a CSV file")
    commands = parser.add_subparsers(dest="command", required=True)
    bills = commands.add_parser("bills", parents=[files], help="print the members' bills")
    bills.add_argument("month", type=Month.parse)
    bills.add_argument("--member", help="only this member's bill")
    statement = commands.add_parser("statement", parents=[files], help="print where the money goes")
    statement.add_argument("month", type=Month.parse)
    day = commands.add_parser("day", parents=[files], help="print how one day was settled")
    day.add_argument("day", type=date.fromisoformat)
    return parser


def _close(args: argparse.Namespace, month: Month) -> ClosedMonth:
    members, balances = read_members(args.cooperative)
    battery, level = read_battery(args.cooperative)
    coop = Cooperative(members, battery, level, balances)
    return close_month(coop, month, read_readings(args.readings))


def _run(args: argparse.Namespace) -> str:
    if args.command == "day":
        closed = _close(args, Month(args.day.year, args.day.month))
        return day_text([result for result in closed.settled if result.interval.day == args.day])
    closed = _close(args, args.month)
    if args.command == "statement":
        return statement_text(closed.statement, str(closed.month), closed.level)
    bills = [bill for bill in closed.bills if args.member in (None, bill.member.id)]
    if not bills:
        raise ValueError(f"no bill for {args.member or 'anyone'} in {closed.month}")
    return "\n\n".join(bill_text(bill) for bill in bills)


def main(argv: list[str] | None = None) -> int:
    """Run one command; a problem with the input is one line on standard error."""
    args = _parser().parse_args(argv)
    try:
        print(_run(args))
    except (OSError, ValueError) as error:
        print(f"lumen: {error}", file=sys.stderr)
        return 1
    return 0
