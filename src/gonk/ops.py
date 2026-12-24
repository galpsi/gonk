"""Operations on an iPod, shared by the command line and the TUI."""

import os
from dataclasses import dataclass

from gonk.gpod import Database, DatabaseError, LibgpodNotFoundError, Playlist, Track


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
