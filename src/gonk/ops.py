"""Operations on an iPod, shared by the command line and the TUI."""

import os
from collections.abc import Mapping
from dataclasses import dataclass

from gonk import backup
from gonk.add import Added, AddError, add_music
from gonk.backup import Backup, BackupError
from gonk.device import read_ipod_ids
from gonk.edit import EditError
from gonk.gpod import DatabaseError, LibgpodNotFoundError, Playlist, Track
from gonk.ipod_copy import open_ipod
from gonk.mapping import MappedTrack, MappingError, TagMapping
from gonk.tags import TagError, read_tags


class OperationError(Exception):
    """An operation failed. The message is written for the user."""


@dataclass(frozen=True)
class Library:
    """A copy of everything gonk reads from an iPod."""

    ipod_name: str
    playlists: list[Playlist]
    tracks: list[Track]


def read_library(mountpoint: str | os.PathLike[str]) -> Library:
    """Read the library of the iPod mounted at `mountpoint`, without changing the iPod.

    Raises `OperationError` if the folder or libgpod is missing, or the database can't be read.
    """
    _check_mountpoint(mountpoint)
    try:
        with open_ipod(mountpoint) as db:
            return Library(db.name, db.playlists(), db.tracks())
    except (BackupError, DatabaseError, LibgpodNotFoundError, OSError) as error:
        raise OperationError(str(error)) from error


def _check_mountpoint(mountpoint: str | os.PathLike[str]) -> None:
    """Raise `OperationError` if there is no folder at `mountpoint`."""
    if not os.path.isdir(mountpoint):
        raise OperationError(
            f"There is no folder at {os.fspath(mountpoint)}. Is the iPod connected and mounted?"
        )


def back_up(mountpoint: str | os.PathLike[str]) -> Backup:
    """Save an iPod's database on the computer. This only reads from the iPod."""
    _check_mountpoint(mountpoint)
    try:
        ipod_ids = read_ipod_ids(mountpoint)
        return backup.save_backup(_main_id(ipod_ids), backup.read_state(mountpoint))
    except (BackupError, OSError) as error:
        raise OperationError(str(error)) from error


def _main_id(ipod_ids: list[str]) -> str:
    """Return the ID to save an iPod's backups under, or an empty string if it has none."""
    return ipod_ids[0] if ipod_ids else ""


def list_backups(mountpoint: str | os.PathLike[str]) -> list[Backup]:
    """Return the backups of the iPod mounted at `mountpoint`, newest first.

    If the iPod has no ID, this returns every iPod's backups.
    """
    _check_mountpoint(mountpoint)
    try:
        return backup.list_backups(read_ipod_ids(mountpoint))
    except OSError as error:
        raise OperationError(str(error)) from error


@dataclass(frozen=True)
class Restored:
    """What `restore` did, or would do.

    `is_needed` is false if the iPod already matched the backup. `previous` is a backup of what
    was replaced, unless nothing was replaced.
    """

    backup: Backup
    is_needed: bool
    previous: Backup | None


def restore(
    mountpoint: str | os.PathLike[str], name: str | None = None, *, dry_run: bool = False
) -> Restored:
    """Put a backup back on an iPod: the one called `name`, or the newest one.

    The current database is backed up first. Raises `OperationError` if anything fails.
    """
    _check_mountpoint(mountpoint)
    previous = None
    try:
        ipod_ids = read_ipod_ids(mountpoint)
        chosen = backup.find_backup(ipod_ids, name)
        new, current = backup.load_state(chosen), backup.read_state(mountpoint)
        if new == current or dry_run:
            return Restored(chosen, new != current, None)
        if current:
            previous = backup.save_backup(_main_id(ipod_ids), current, is_automatic=True)
        backup.install(mountpoint, new, current)
    except (BackupError, OSError) as error:
        message = str(error)
        if previous:
            message += f". What was on the iPod is backed up as {previous.name}"
        raise OperationError(message) from error
    return Restored(chosen, True, previous)


def add(
    mountpoint: str | os.PathLike[str],
    files: list[str],
    mapping: TagMapping,
    *,
    dry_run: bool = False,
) -> Added:
    """Add music files to an iPod. Songs it already has are skipped.

    The database is backed up first. Raises `OperationError` if anything fails.
    """
    _check_mountpoint(mountpoint)
    try:
        return add_music(mountpoint, files, mapping, dry_run=dry_run)
    except (
        AddError,
        BackupError,
        DatabaseError,
        EditError,
        LibgpodNotFoundError,
        OSError,
    ) as error:
        raise OperationError(str(error)) from error


def create_mapping(scripts: Mapping[str, str]) -> TagMapping:
    """Create a mapping from scripts, keyed by iPod field.

    Raises `OperationError` if a field is unknown or a script has a mistake.
    """
    try:
        return TagMapping(scripts)
    except MappingError as error:
        raise OperationError(str(error)) from error


def preview(path: str | os.PathLike[str], mapping: TagMapping) -> MappedTrack:
    """Return what an iPod would get for a music file, without changing the file.

    Raises `OperationError` if the file's tags can't be read.
    """
    try:
        return mapping.apply(read_tags(path))
    except TagError as error:
        raise OperationError(f"{os.fspath(path)}: {error}") from error
