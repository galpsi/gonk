"""Operations on an iPod, shared by the command line and the TUI."""

import os
from collections.abc import Mapping
from dataclasses import dataclass

from gonk import backup
from gonk.add import Added, add_music
from gonk.backup import Backup
from gonk.config import read_config
from gonk.device import read_ipod_ids
from gonk.errors import GonkError
from gonk.gpod import Playlist, Track
from gonk.ipod_copy import open_ipod
from gonk.ipod_files import read_database_files, replace_database_files
from gonk.mapping import MappedTrack, TagMapping
from gonk.playlist import (
    AddedToPlaylist,
    PlaylistContents,
    add_songs_to_playlist,
    read_playlists_called,
)
from gonk.remove import Found, Removed, find_songs, remove_songs
from gonk.songs import album_order
from gonk.tags import TagError, read_tags
from gonk.types import Progress, StrPath
from gonk.update import Updated, update_songs


class OperationError(GonkError):
    """An operation failed. The message is written for the user."""


@dataclass(frozen=True)
class Library:
    """A copy of everything gonk reads from an iPod."""

    ipod_name: str
    playlists: list[Playlist]
    tracks: list[Track]


def read_library(mountpoint: StrPath) -> Library:
    """Read the library of the iPod mounted at `mountpoint`, without changing the iPod.

    The tracks are sorted by artist and album, because the database has them in no useful order.
    Raises `OperationError` if the folder or libgpod is missing, or the database can't be read.
    """
    _check_mountpoint(mountpoint)
    try:
        with open_ipod(mountpoint) as db:
            return Library(db.name, db.playlists(), sorted(db.tracks(), key=album_order))
    except (GonkError, OSError) as error:
        raise OperationError(str(error)) from error


def _check_mountpoint(mountpoint: StrPath) -> None:
    """Raise `OperationError` if there is no folder at `mountpoint`."""
    if not os.path.isdir(mountpoint):
        raise OperationError(
            f"There is no folder at {os.fspath(mountpoint)}. Is the iPod connected and mounted?"
        )


def back_up(mountpoint: StrPath) -> Backup:
    """Save an iPod's database on the computer. This only reads from the iPod."""
    _check_mountpoint(mountpoint)
    try:
        return backup.save_backup(read_ipod_ids(mountpoint), read_database_files(mountpoint))
    except (GonkError, OSError) as error:
        raise OperationError(str(error)) from error


def list_backups(mountpoint: StrPath) -> list[Backup]:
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


def restore(mountpoint: StrPath, name: str | None = None, *, dry_run: bool = False) -> Restored:
    """Put a backup back on an iPod: the one called `name`, or the newest one.

    The current database is backed up first. Raises `OperationError` if anything fails.
    """
    _check_mountpoint(mountpoint)
    previous = None
    try:
        ipod_ids = read_ipod_ids(mountpoint)
        chosen = backup.find_backup(ipod_ids, name)
        new, current = backup.load_backup_files(chosen), read_database_files(mountpoint)
        if new == current or dry_run:
            return Restored(chosen, new != current, None)
        if current:
            previous = backup.save_backup(ipod_ids, current, is_automatic=True)
        replace_database_files(mountpoint, new, current)
    except (GonkError, OSError) as error:
        message = str(error)
        if previous:
            message += f". What was on the iPod is backed up as {previous.name}"
        raise OperationError(message) from error
    backup.delete_old_backups(ipod_ids)
    return Restored(chosen, True, previous)


def add(
    mountpoint: StrPath,
    files: list[str],
    mapping: TagMapping,
    *,
    dry_run: bool = False,
    progress: Progress | None = None,
) -> Added:
    """Add music files to an iPod. Songs it already has are skipped.

    Files that iPods can't play are converted, with the settings in the config file, and `progress`
    is called after each one. The database is backed up first. Raises `OperationError` if anything
    fails.
    """
    _check_mountpoint(mountpoint)
    try:
        conversion = read_config().conversion
        return add_music(mountpoint, files, mapping, conversion, dry_run=dry_run, progress=progress)
    except (GonkError, OSError) as error:
        raise OperationError(str(error)) from error


def find(mountpoint: StrPath, wanted: Mapping[str, str]) -> Found:
    """Find songs on an iPod whose fields have the `wanted` text, without changing the iPod.

    Raises `OperationError` if `wanted` is empty, or the database can't be read.
    """
    _check_mountpoint(mountpoint)
    try:
        return find_songs(mountpoint, wanted)
    except (GonkError, OSError) as error:
        raise OperationError(str(error)) from error


def remove(mountpoint: StrPath, songs: dict[int, Track], *, dry_run: bool = False) -> Removed:
    """Remove songs that `find` found from an iPod, and delete their music files for good.

    The database is backed up first. Raises `OperationError` if anything fails.
    """
    _check_mountpoint(mountpoint)
    try:
        return remove_songs(mountpoint, songs, dry_run=dry_run)
    except (GonkError, OSError) as error:
        raise OperationError(str(error)) from error


def find_playlists(mountpoint: StrPath, name: str) -> list[PlaylistContents]:
    """Return the iPod's playlists with this name and their songs, without changing the iPod.

    Raises `OperationError` if there are none, or the database can't be read.
    """
    _check_mountpoint(mountpoint)
    try:
        return read_playlists_called(mountpoint, name)
    except (GonkError, OSError) as error:
        raise OperationError(str(error)) from error


def add_to_playlist(
    mountpoint: StrPath, name: str, songs: Mapping[int, Track], *, dry_run: bool = False
) -> AddedToPlaylist:
    """Add songs that `find` found to a playlist, which is created if the iPod doesn't have it.

    The database is backed up first. Raises `OperationError` if anything fails.
    """
    _check_mountpoint(mountpoint)
    try:
        return add_songs_to_playlist(mountpoint, name, songs, dry_run=dry_run)
    except (GonkError, OSError) as error:
        raise OperationError(str(error)) from error


def update(
    mountpoint: StrPath,
    paths: list[str],
    mapping: TagMapping,
    old_mappings: list[TagMapping],
    *,
    dry_run: bool = False,
    progress: Progress | None = None,
) -> Updated:
    """Update the tags of the songs on an iPod, from their music files.

    `paths` are files and folders to search for songs whose music file gonk doesn't know, and
    `progress` is called after reading each file. The database is backed up first. Raises
    `OperationError` if anything fails.
    """
    _check_mountpoint(mountpoint)
    try:
        return update_songs(
            mountpoint, paths, mapping, old_mappings, dry_run=dry_run, progress=progress
        )
    except (GonkError, OSError) as error:
        raise OperationError(str(error)) from error


def create_mapping(scripts: Mapping[str, str]) -> TagMapping:
    """Create a mapping from the config file and `scripts`, which are used first.

    Raises `OperationError` if either has a mistake.
    """
    try:
        return TagMapping({**read_config().scripts, **scripts})
    except (GonkError, OSError) as error:
        raise OperationError(str(error)) from error


def preview(path: StrPath, mapping: TagMapping) -> MappedTrack:
    """Return what an iPod would get for a music file, without changing the file.

    Raises `OperationError` if the file's tags can't be read.
    """
    try:
        return mapping.apply(read_tags(path))
    except TagError as error:
        raise OperationError(f"{os.fspath(path)}: {error}") from error
