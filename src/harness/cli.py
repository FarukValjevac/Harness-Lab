"""Command-line entry point: `harness <command>`."""

import argparse
import sys
from collections.abc import Sequence

from harness import __version__
from harness.config import load_config
from harness.model import ModelError, create_model


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="harness",
        description="Run a coding or research agent inside a harness of guides, checks and memory.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="<command>")
    commands.add_parser("ping", help="check that the configured model answers")
    return parser


def ping() -> int:
    config = load_config()
    print(f"{config.model.provider} · {config.model.model} · {config.model.url()}")
    try:
        reply = create_model(config.model).chat([{"role": "user", "content": "Reply with the word OK."}])
    except ModelError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"model says: {reply.content.strip()[:200]}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "ping":
        return ping()
    build_parser().print_help()
    return 0
