"""Command-line entry point.

Subcommands (add, rm, tui) are added milestone by milestone.
"""

import argparse
import io
import os
import sys
import unicodedata

from gonk import __version__
from gonk.mapping import MappedTrack
from gonk.ops import Library, OperationError, create_mapping, preview, read_library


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
    ls.set_defaults(run=_ls)

    preview_parser = commands.add_parser(
        "preview", help="show what an iPod would get from music files, without needing one"
    )
    preview_parser.add_argument(
        "files", nargs="+", metavar="FILE", help="a FLAC, MP3, M4A, M4B or Ogg file"
    )
    preview_parser.add_argument(
        "--map",
        action="append",
        default=[],
        type=_field_and_script,
        metavar="FIELD=SCRIPT",
        help="fill an iPod field from a title-formatting script, such as "
        "'album=[$year(%%date%%): ]%%album%%' (can be repeated)",
    )
    preview_parser.set_defaults(run=_preview)
    return parser


def _field_and_script(argument: str) -> tuple[str, str]:
    """Split the value of --map into an iPod field and a script."""
    field, equals, script = argument.partition("=")
    if not equals:
        raise argparse.ArgumentTypeError(f"'{argument}' should look like FIELD=SCRIPT")
    return field.strip().lower(), script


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
        exit_code: int = args.run(args)
        sys.stdout.flush()
    except OperationError as error:
        _print_error(error)
        return 1
    except BrokenPipeError:
        # `gonk ls | head` closes the pipe early. Python flushes stdout again at exit, so
        # point it somewhere harmless to avoid a second error.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 1
    return exit_code


def _ls(args: argparse.Namespace) -> int:
    """Run `gonk ls`."""
    print(format_library(read_library(args.mountpoint)))
    return 0


def _preview(args: argparse.Namespace) -> int:
    """Run `gonk preview`. Files that can't be read don't stop the others."""
    mapping = create_mapping(dict(args.map))
    exit_code = 0
    for path in args.files:
        try:
            print(format_preview(path, preview(path, mapping)))
        except OperationError as error:
            _print_error(error)
            exit_code = 1
    return exit_code


def _print_error(error: OperationError) -> None:
    """Print an error on one line. It can contain a file name, which could hold anything."""
    print(f"gonk: {_printable(str(error))}", file=sys.stderr)


def format_preview(path: str, track: MappedTrack) -> str:
    """Format a track as the text `gonk preview` prints."""
    values = {
        **{field: _printable(text) for field, text in track.text.items()},
        "compilation": "yes" if track.compilation else "no",
        "year": str(track.year or ""),
        "track": _number_of_total(track.track_number, track.track_total),
        "disc": _number_of_total(track.disc_number, track.disc_total),
    }
    width = max(len(field) for field in values) + 1
    lines = [f"  {field + ':':{width}} {value or '(empty)'}" for field, value in values.items()]
    return "\n".join([_printable(path), *lines])


def _number_of_total(number: int, total: int) -> str:
    """Format a track or disc number, such as "2", "2 of 10" or "? of 10"."""
    if total:
        return f"{number or '?'} of {total}"
    return str(number or "")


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
