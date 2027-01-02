"""Command-line entry point.

Subcommands (tui) are added milestone by milestone.
"""

import argparse
import io
import os
import shlex
import sys

from gonk import __version__
from gonk.backup import Backup
from gonk.formatting import (
    format_added,
    format_added_to_playlist,
    format_backups,
    format_found,
    format_library,
    format_playlist_songs,
    format_playlists,
    format_preview,
    format_removed,
    format_updated,
    printable,
)
from gonk.ops import (
    OperationError,
    add,
    add_to_playlist,
    back_up,
    create_mapping,
    find,
    find_playlists,
    list_backups,
    preview,
    read_library,
    remove,
    restore,
    update,
)
from gonk.remove import Found
from gonk.types import Progress

SEARCH_FIELDS = ("artist", "album", "title")


def build_parser() -> argparse.ArgumentParser:
    """Build the parser for gonk's command line."""
    parser = argparse.ArgumentParser(
        prog="gonk",
        description="Manage classic iPods from the terminal.",
    )
    parser.add_argument("--version", action="version", version=f"gonk {__version__}")
    commands = parser.add_subparsers(dest="command", title="commands")
    ls = commands.add_parser("ls", help="list an iPod's playlists and tracks")
    _add_mountpoint_argument(ls)
    ls.set_defaults(run=_run_ls)

    backup_parser = commands.add_parser("backup", help="save an iPod's database on this computer")
    _add_mountpoint_argument(backup_parser)
    backup_parser.set_defaults(run=_run_backup)

    restore_parser = commands.add_parser(
        "restore",
        help="put a saved database back on an iPod",
        description="Put a saved database back on an iPod. Music files aren't part of a backup, "
        "so songs deleted since then would be listed but not play.",
    )
    _add_mountpoint_argument(restore_parser)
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
    restore_parser.set_defaults(run=_run_restore)

    preview_parser = commands.add_parser(
        "preview", help="show what an iPod would get from music files, without needing one"
    )
    preview_parser.add_argument(
        "files", nargs="+", metavar="FILE", help="a FLAC, MP3, M4A, M4B or Ogg file"
    )
    _add_mapping_option(preview_parser)
    preview_parser.set_defaults(run=_run_preview)

    add_parser = commands.add_parser(
        "add",
        help="add music files to an iPod",
        description="Add music files to an iPod. Songs that it already has are skipped. FLAC and "
        "Ogg files are converted with ffmpeg.",
    )
    _add_mountpoint_argument(add_parser)
    add_parser.add_argument(
        "files", nargs="+", metavar="FILE", help="an MP3, M4A, FLAC or Ogg file"
    )
    _add_mapping_option(add_parser)
    add_parser.add_argument(
        "--dry-run", action="store_true", help="check everything, but don't change the iPod"
    )
    add_parser.set_defaults(run=_run_add)

    update_parser = commands.add_parser(
        "update",
        help="update the tags of songs on an iPod",
        description="Update the tags of songs on an iPod from their music files, for example after "
        "changing the mapping. Play counts, ratings, playlists and the music itself stay the same. "
        "Podcasts are left alone.",
    )
    _add_mountpoint_argument(update_parser)
    update_parser.add_argument(
        "paths",
        nargs="*",
        metavar="FILE_OR_FOLDER",
        help="where to look for songs whose music file gonk doesn't know yet",
    )
    _add_mapping_option(update_parser)
    update_parser.add_argument(
        "--old-map",
        action="append",
        default=[],
        type=_split_field_and_script,
        metavar="FIELD=SCRIPT",
        help="a script that songs on the iPod were added with before, if gonk doesn't know it, "
        "such as 'album=%%date%% %%album%%'. Other fields use the current mapping "
        "(can be repeated)",
    )
    update_parser.add_argument(
        "--dry-run", action="store_true", help="list the changes, but don't change the iPod"
    )
    update_parser.add_argument(
        "--verbose", action="store_true", help="list every song, and all of its changes"
    )
    update_parser.set_defaults(run=_run_update)

    rm_parser = commands.add_parser(
        "rm",
        help="remove songs from an iPod",
        description="Remove songs from an iPod, and delete their music files for good. A song has "
        "to match every option that is given. The whole text has to match, but upper and lower "
        "case don't matter. Podcasts are left alone.",
    )
    _add_mountpoint_argument(rm_parser)
    for field in SEARCH_FIELDS:
        rm_parser.add_argument(f"--{field}", help=f"remove songs with this {field}")
    rm_parser.add_argument("--yes", action="store_true", help="don't ask before removing")
    rm_parser.add_argument(
        "--dry-run", action="store_true", help="list the songs, but don't change the iPod"
    )
    rm_parser.set_defaults(run=_run_rm)

    playlist_parser = commands.add_parser("playlist", help="show or change an iPod's playlists")
    playlist_commands = playlist_parser.add_subparsers(title="commands", required=True)
    playlist_ls_parser = playlist_commands.add_parser(
        "ls",
        help="list the playlists, or the songs in one",
        description="List the playlists on an iPod, or the songs in one of them. `gonk ls` lists "
        "the whole library.",
    )
    _add_mountpoint_argument(playlist_ls_parser)
    playlist_ls_parser.add_argument("name", nargs="?", help="list the songs in this playlist")
    playlist_ls_parser.set_defaults(run=_run_playlist_ls)

    playlist_add_parser = playlist_commands.add_parser(
        "add",
        help="add songs on the iPod to a playlist",
        description="Add songs that are already on the iPod to the end of a playlist. The "
        "playlist is created if there is none with that name. A song has to match every option "
        "that is given. The whole text has to match, but upper and lower case don't matter. "
        "Podcasts are left alone.",
    )
    _add_mountpoint_argument(playlist_add_parser)
    playlist_add_parser.add_argument("name", help="the name of the playlist")
    for field in SEARCH_FIELDS:
        playlist_add_parser.add_argument(f"--{field}", help=f"add songs with this {field}")
    playlist_add_parser.add_argument(
        "--dry-run", action="store_true", help="list the songs, but don't change the iPod"
    )
    playlist_add_parser.set_defaults(run=_run_playlist_add)
    return parser


def _add_mapping_option(parser: argparse.ArgumentParser) -> None:
    """Add the option that fills iPod fields from scripts."""
    parser.add_argument(
        "--map",
        action="append",
        default=[],
        type=_split_field_and_script,
        metavar="FIELD=SCRIPT",
        help="fill an iPod field from a title-formatting script, such as "
        "'album=[$year(%%date%%): ]%%album%%'. This is used instead of the config file's script "
        "for that field (can be repeated)",
    )


def _add_mountpoint_argument(parser: argparse.ArgumentParser) -> None:
    """Add the argument that says which iPod to use."""
    parser.add_argument("mountpoint", help="folder where the iPod is mounted, such as /media/ipod")


def _split_field_and_script(argument: str) -> tuple[str, str]:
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


def _run_ls(args: argparse.Namespace) -> int:
    """Run `gonk ls`."""
    print(format_library(read_library(args.mountpoint)))
    return 0


def _run_backup(args: argparse.Namespace) -> int:
    """Run `gonk backup`."""
    print(f"Saved the iPod's database in {printable(str(back_up(args.mountpoint).folder))}")
    return 0


def _run_restore(args: argparse.Namespace) -> int:
    """Run `gonk restore`."""
    if args.list:
        print(format_backups(list_backups(args.mountpoint)))
        return 0
    result = restore(args.mountpoint, args.backup_name, dry_run=args.dry_run)
    name = printable(result.backup.name)
    if not result.is_needed:
        print(f"The iPod already matches the backup {name}. Nothing was changed.")
    elif args.dry_run:
        print(f"Would restore the backup {name}. Nothing was changed.")
    else:
        print(f"Restored the backup {name}.")
        print("Songs deleted since the backup are listed again, but won't play.")
        if result.previous and not result.previous.has_database:
            folder = printable(str(result.previous.folder))
            print(f"The iPod had no database. Its other files were saved in {folder}")
        elif result.previous:
            print(f"To undo this: {_format_restore_command(args.mountpoint, result.previous)}")
    return 0


def _format_restore_command(mountpoint: str, backup: Backup) -> str:
    """Return the command that puts a backup back."""
    return printable(shlex.join(["gonk", "restore", mountpoint, "--from", backup.name]))


def _run_add(args: argparse.Namespace) -> int:
    """Run `gonk add`."""
    result = add(
        args.mountpoint,
        args.files,
        create_mapping(dict(args.map)),
        dry_run=args.dry_run,
        progress=_create_progress_counter("Converted"),
    )
    print(format_added(result))
    if result.backup:
        print(f"To undo this: {_format_restore_command(args.mountpoint, result.backup)}")
        print("That leaves the copied music files on the iPod, where they only take up space.")
    return 0


def _run_update(args: argparse.Namespace) -> int:
    """Run `gonk update`."""
    scripts = dict(args.map)
    old_mappings = [create_mapping({**scripts, **dict(args.old_map)})] if args.old_map else []
    result = update(
        args.mountpoint,
        args.paths,
        create_mapping(scripts),
        old_mappings,
        dry_run=args.dry_run,
        progress=_create_progress_counter("Read"),
    )
    print(format_updated(result, verbose=args.verbose))
    if result.backup:
        print(f"To undo this: {_format_restore_command(args.mountpoint, result.backup)}")
    return 0


def _find_wanted_songs(args: argparse.Namespace) -> Found:
    """Find the songs that match the search options."""
    options = {field: getattr(args, field) for field in SEARCH_FIELDS}
    wanted = {field: text for field, text in options.items() if text is not None}
    return find(args.mountpoint, wanted)


def _run_playlist_ls(args: argparse.Namespace) -> int:
    """Run `gonk playlist ls`."""
    if args.name is None:
        print(format_playlists(read_library(args.mountpoint)))
    else:
        print(format_playlist_songs(find_playlists(args.mountpoint, args.name)))
    return 0


def _run_playlist_add(args: argparse.Namespace) -> int:
    """Run `gonk playlist add`."""
    found = _find_wanted_songs(args)
    if not found.songs:
        print(format_found(found, []))
        return 0
    result = add_to_playlist(args.mountpoint, args.name, found.songs, dry_run=args.dry_run)
    print(format_added_to_playlist(found, result))
    if result.backup:
        print(f"To undo this: {_format_restore_command(args.mountpoint, result.backup)}")
    return 0


def _run_rm(args: argparse.Namespace) -> int:
    """Run `gonk rm`."""
    found = _find_wanted_songs(args)
    if not found.songs:
        print(format_found(found, []))
        return 0
    # Find out whether it would work before asking.
    check = remove(args.mountpoint, found.songs, dry_run=True)
    print(format_found(found, check.playlist_files_not_kept))
    if args.dry_run:
        print("Nothing was changed.")
        return 0
    if not args.yes and not _confirm_removal():
        print("Nothing was changed.")
        return 1
    result = remove(args.mountpoint, found.songs)
    print(format_removed(result, len(found.songs)))
    return 1 if result.files_left else 0


def _confirm_removal() -> bool:
    """Ask whether to remove the songs. Anything but yes means no."""
    if not sys.stdin.isatty():
        raise OperationError("There is no terminal to ask in. Use --yes to remove the songs")
    print("The music files will be deleted for good. gonk restore can't bring them back.")
    try:
        return input("Remove these songs? [y/N] ").strip().lower() in ("y", "yes")
    except (EOFError, KeyboardInterrupt):
        print()
        return False


def _create_progress_counter(action: str) -> Progress | None:
    """Return a function that shows how many files are done, such as "Read 5 of 20 files"."""
    # In a file or a pipe, the counter would only be clutter.
    if not sys.stderr.isatty():
        return None

    def show_progress(files_done: int, file_count: int) -> None:
        """Show the numbers on one line, which is written over each time."""
        end = "\n" if files_done == file_count else "\r"
        print(f"{action} {files_done} of {file_count} files", end=end, file=sys.stderr, flush=True)

    return show_progress


def _run_preview(args: argparse.Namespace) -> int:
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
    print(f"gonk: {printable(str(error))}", file=sys.stderr)
