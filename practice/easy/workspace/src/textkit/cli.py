"""Command-line interface: `python -m textkit <command> <text>`."""

import sys
from collections.abc import Callable

from textkit.core import title_case

COMMANDS: dict[str, Callable[[str], str]] = {"title": title_case}


def main(argv: list[str] | None = None) -> int:
    """Run a command on the given text and print the result."""
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2 or args[0] not in COMMANDS:
        print(f"usage: textkit {{{'|'.join(COMMANDS)}}} TEXT", file=sys.stderr)
        return 2
    print(COMMANDS[args[0]](args[1]))
    return 0
