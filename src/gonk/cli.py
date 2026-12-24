"""Command-line entry point.

Subcommands (preview, add, rm, tui) are added milestone by milestone.
"""

import argparse
import io
import os
import sys
import unicodedata

from gonk import __version__
from gonk.ops import Library, OperationError, read_library


def build_parser() -> argparse.ArgumentParser:
    """Build the parser for gonk's command line."""
    parser = argparse.ArgumentParser(
        prog="gonk",
        description="Manage classic iPods from the terminal.",
    )
    parser.add_argument("--version", action="version", version=f"gonk {__version__}")
    commands = parser.add_subparsers(dest="command", title="commands")
    ls = commands.add_parser("ls", help="list an iPod's playlists and tracks")
    ls.add_argument("mountpoint", help="folder where the iPod is mounted, such as /media/ipod")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run gonk and return its exit code. Without `argv`, use the process's arguments."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    if isinstance(sys.stdout, io.TextIOWrapper):
        # Some terminals can't show every character, and one tag shouldn't stop the listing.
        sys.stdout.reconfigure(errors="replace")
    try:
        print(format_library(read_library(args.mountpoint)), flush=True)
    except OperationError as error:
        print(f"gonk: {error}", file=sys.stderr)
        return 1
    except BrokenPipeError:
        # `gonk ls | head` closes the pipe early. Python flushes stdout again at exit, so
        # point it somewhere harmless to avoid a second error.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 1
    return 0


def format_library(library: Library) -> str:
    """Format a library as the text `gonk ls` prints."""
    lines = [_printable(library.ipod_name) or "Unnamed iPod", "", "Playlists:"]
    for playlist in library.playlists:
        note = " (whole library)" if playlist.is_master else ""
        name = _printable(playlist.name) or "Unnamed playlist"
        lines.append(f"  {name}: {_track_count(len(playlist.tracks))}{note}")

    lines.append("")
    if not library.tracks:
        lines.append("No tracks")
        return "\n".join(lines)
    lines.append(f"{_track_count(len(library.tracks))}:")
    for track in library.tracks:
        artist = _printable(track.artist) or "Unknown artist"
        album = _printable(track.album) or "Unknown album"
        title = _printable(track.title) or "Untitled"
        lines.append(f"  {artist} - {album} - {title}")
    return "\n".join(lines)


def _track_count(count: int) -> str:
    """Format a number of tracks, such as "1 track" or "2 tracks"."""
    return f"{count} track" if count == 1 else f"{count} tracks"


def _printable(text: str) -> str:
    """Replace control characters, which could split a line or send commands to the terminal."""
    return "".join("\ufffd" if unicodedata.category(char) == "Cc" else char for char in text)
