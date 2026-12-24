"""Command-line entry point.

Subcommands (ls, preview, add, rm, tui) are added milestone by milestone.
"""

import argparse

from gonk import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gonk",
        description="Manage classic iPods from the terminal.",
    )
    parser.add_argument("--version", action="version", version=f"gonk {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_help()
    return 0
