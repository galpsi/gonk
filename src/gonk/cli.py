"""Command-line entry point.

Subcommands (rm, tui) are added milestone by milestone.
"""

import argparse
import io
import math
import os
import shlex
import sys
import time
import unicodedata

from gonk import __version__
from gonk.add import Added
from gonk.backup import Backup
from gonk.gpod import Track
from gonk.mapping import MappedTrack
from gonk.ops import (
    Library,
    OperationError,
    add,
    back_up,
    create_mapping,
    list_backups,
    preview,
    read_library,
    restore,
)


def build_parser() -> argparse.ArgumentParser:
    """Build the parser for gonk's command line."""
    parser = argparse.ArgumentParser(
        prog="gonk",
        description="Manage classic iPods from the terminal.",
    )
    parser.add_argument("--version", action="version", version=f"gonk {__version__}")
    commands = parser.add_subparsers(dest="command", title="commands")
    ls = commands.add_parser("ls", help="list an iPod's playlists and tracks")
    _add_mountpoint(ls)
    ls.set_defaults(run=_ls)

    backup_parser = commands.add_parser("backup", help="save an iPod's database on this computer")
    _add_mountpoint(backup_parser)
    backup_parser.set_defaults(run=_backup)

    restore_parser = commands.add_parser(
        "restore",
        help="put a saved database back on an iPod",
        description="Put a saved database back on an iPod. Music files aren't part of a backup, "
        "so songs deleted since then would be listed but not play.",
    )
    _add_mountpoint(restore_parser)
    action = restore_parser.add_mutually_exclusive_group()
    action.add_argument("--list", action="store_true", help="only list this iPod's backups")
    action.add_argument(
        "--dry-run", action="store_true", help="check the backup, but don't change the iPod"
    )
    restore_parser.add_argument(
        "--from",
        dest="backup_name",
        metavar="BACKUP",
        help="the name of the backup to use, instead of the newest one you made",
    )
    restore_parser.set_defaults(run=_restore)

    preview_parser = commands.add_parser(
        "preview", help="show what an iPod would get from music files, without needing one"
    )
    preview_parser.add_argument(
        "files", nargs="+", metavar="FILE", help="a FLAC, MP3, M4A, M4B or Ogg file"
    )
    _add_mapping(preview_parser)
    preview_parser.set_defaults(run=_preview)

    add_parser = commands.add_parser(
        "add",
        help="add music files to an iPod",
        description="Add music files to an iPod. Songs that it already has are skipped. FLAC and "
        "Ogg files are converted with ffmpeg.",
    )
    _add_mountpoint(add_parser)
    add_parser.add_argument(
        "files", nargs="+", metavar="FILE", help="an MP3, M4A, FLAC or Ogg file"
    )
    _add_mapping(add_parser)
    add_parser.add_argument(
        "--dry-run", action="store_true", help="check everything, but don't change the iPod"
    )
    add_parser.set_defaults(run=_add)
    return parser


def _add_mapping(parser: argparse.ArgumentParser) -> None:
    """Add the option that fills iPod fields from scripts."""
    parser.add_argument(
        "--map",
        action="append",
        default=[],
        type=_field_and_script,
        metavar="FIELD=SCRIPT",
        help="fill an iPod field from a title-formatting script, such as "
        "'album=[$year(%%date%%): ]%%album%%'. This is used instead of the config file's script "
        "for that field (can be repeated)",
    )


def _add_mountpoint(parser: argparse.ArgumentParser) -> None:
    """Add the argument that says which iPod to use."""
    parser.add_argument("mountpoint", help="folder where the iPod is mounted, such as /media/ipod")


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


def _backup(args: argparse.Namespace) -> int:
    """Run `gonk backup`."""
    print(f"Saved the iPod's database in {_printable(str(back_up(args.mountpoint).folder))}")
    return 0


def _restore(args: argparse.Namespace) -> int:
    """Run `gonk restore`."""
    if args.list:
        print(format_backups(list_backups(args.mountpoint)))
        return 0
    result = restore(args.mountpoint, args.backup_name, dry_run=args.dry_run)
    name = _printable(result.backup.name)
    if not result.is_needed:
        print(f"The iPod already matches the backup {name}. Nothing was changed.")
    elif args.dry_run:
        print(f"Would restore the backup {name}. Nothing was changed.")
    else:
        print(f"Restored the backup {name}.")
        print("Songs deleted since the backup are listed again, but won't play.")
        if result.previous and not result.previous.has_database:
            folder = _printable(str(result.previous.folder))
            print(f"The iPod had no database. Its other files were saved in {folder}")
        elif result.previous:
            print(f"To undo this: {_restore_command(args.mountpoint, result.previous)}")
    return 0


def _restore_command(mountpoint: str, backup: Backup) -> str:
    """Return the command that puts a backup back."""
    return _printable(shlex.join(["gonk", "restore", mountpoint, "--from", backup.name]))


def _add(args: argparse.Namespace) -> int:
    """Run `gonk add`."""
    result = add(
        args.mountpoint,
        args.files,
        create_mapping(dict(args.map)),
        dry_run=args.dry_run,
        # In a file or a pipe, the counter would only be clutter.
        progress=_show_progress if sys.stderr.isatty() else None,
    )
    print(format_added(result))
    if result.backup:
        print(f"To undo this: {_restore_command(args.mountpoint, result.backup)}")
        print("That leaves the copied music files on the iPod, where they only take up space.")
    return 0


def _show_progress(done: int, total: int) -> None:
    """Show how many files are converted, on one line that is written over each time."""
    end = "\n" if done == total else "\r"
    print(f"Converted {done} of {total} files", end=end, file=sys.stderr, flush=True)


def format_added(result: Added) -> str:
    """Format the songs that were added, or would be, as the text `gonk add` prints."""
    lines = [f"Already on the iPod: {_printable(source)}" for source in result.skipped]
    lines += [
        f"Listed on the iPod, but its music file is missing: {_printable(source)}"
        for source in result.missing
    ]
    if not result.tracks:
        return "\n".join([*lines, "Nothing was changed."])
    count = _track_count(len(result.tracks))
    if result.backup:
        lines.append(f"Added {count}:")
    else:
        size = math.ceil(sum(track.size_bytes for track in result.tracks) / 1_000_000)
        lines.append(f"Would add {count}, about {size} MB:")
    for track in result.tracks:
        name = track.file_type.removesuffix(" audio file")
        note = f" (converted to {name})" if track in result.converted else ""
        lines.append(_track_line(track) + note)
    if result.left_out:
        lines.append(
            f"On-the-go playlists that aren't kept on the iPod: {', '.join(result.left_out)}. "
            "They are probably old ones that it already has as normal playlists. "
            "The backup made before the change has them."
        )
    if not result.backup:
        lines.append("Nothing was changed.")
    return "\n".join(lines)


def format_backups(backups: list[Backup]) -> str:
    """Format backups as the text `gonk restore --list` prints."""
    if not backups:
        return "There are no backups of this iPod."
    lines = []
    for backup in backups:
        created = time.strftime("%Y-%m-%d %H:%M", time.localtime(backup.created))
        note = " (automatic, from before a change)" if backup.is_automatic else ""
        lines.append(f"{_printable(backup.name)}  made {created}{note}")
    return "\n".join(lines)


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
    lines += [_track_line(track) for track in library.tracks]
    return "\n".join(lines)


def _track_line(track: Track) -> str:
    """Format a track as one line of a list."""
    artist = _printable(track.artist) or "Unknown artist"
    album = _printable(track.album) or "Unknown album"
    title = _printable(track.title) or "Untitled"
    return f"  {artist} - {album} - {title}"


def _track_count(count: int) -> str:
    """Format a number of tracks, such as "1 track" or "2 tracks"."""
    return f"{count} track" if count == 1 else f"{count} tracks"


def _printable(text: str) -> str:
    """Replace control characters, which could split a line or send commands to the terminal."""
    return "".join("\ufffd" if unicodedata.category(char) == "Cc" else char for char in text)
