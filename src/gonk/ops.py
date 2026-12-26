"""Operations on an iPod, shared by the command line and the TUI."""

import os
from collections.abc import Mapping
from dataclasses import dataclass

from gonk.gpod import Database, DatabaseError, LibgpodNotFoundError, Playlist, Track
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
    if not os.path.isdir(mountpoint):
        raise OperationError(
            f"There is no folder at {os.fspath(mountpoint)}. Is the iPod connected and mounted?"
        )
    try:
        with Database.open(mountpoint) as db:
            return Library(db.name, db.playlists(), db.tracks())
    except (DatabaseError, LibgpodNotFoundError) as error:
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
