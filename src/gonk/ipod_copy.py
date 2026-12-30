"""Open an iPod's database without the empty playlist files that libgpod can't read."""

import os
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from gonk.device import DEVICE_FOLDER
from gonk.gpod import Database, DatabaseError
from gonk.ipod_files import State, read_database_files, write_database_files
from gonk.types import StrPath

PLAYLIST = "OTGPlaylistInfo"
# What a playlist file starts with. The iPod's processor decides the byte order.
PLAYLIST_STARTS = (b"mhpo", b"ophm")


@contextmanager
def open_ipod(mountpoint: StrPath) -> Iterator[Database]:
    """Open an iPod's database for reading. Raises `DatabaseError`, `IpodFileError` or `OSError`."""
    state = read_database_files(mountpoint)
    if leave_out_empty_playlists(state) == state:
        with Database.open(mountpoint) as db:
            yield db
        return
    # libgpod reads every file in the iPod's folder, so it needs a folder without the empty ones.
    with TemporaryDirectory(prefix="gonk-") as folder:
        copy_ipod(mountpoint, state, folder)
        try:
            with Database.open(folder) as db:
                yield db
        except DatabaseError as error:
            # The temporary folder would mean nothing to the user.
            raise DatabaseError(str(error).replace(folder, os.fspath(mountpoint))) from error


def copy_ipod(mountpoint: StrPath, state: State, copy: StrPath) -> None:
    """Make a folder that libgpod takes for the iPod, without the music and empty playlists."""
    write_database_files(copy, leave_out_empty_playlists(state))
    if Path(mountpoint, DEVICE_FOLDER).is_dir():
        shutil.copytree(Path(mountpoint, DEVICE_FOLDER), Path(copy, DEVICE_FOLDER))


def leave_out_empty_playlists(state: State) -> State:
    """Leave out empty playlists, such as the one an iPod keeps after a playlist is cleared.

    Raises `DatabaseError` if a playlist is damaged, because libgpod's own error would blame the
    database.
    """
    playlists = list_readable_playlists(state)
    full = [name for name in playlists if state[name]]
    for name in full:
        if not state[name].startswith(PLAYLIST_STARTS):
            raise DatabaseError(
                f"The iPod's {name} file is damaged, so gonk can't use its database"
            )
    others = {name: data for name, data in state.items() if name not in playlists}
    # Without new numbers, libgpod would stop at the gap that an empty file leaves.
    return others | {_playlist_name(number): state[name] for number, name in enumerate(full)}


def list_readable_playlists(state: State) -> list[str]:
    """Return the on-the-go playlist files that gonk uses. Like libgpod, it stops at a gap."""
    names: list[str] = []
    while (name := _playlist_name(len(names))) in state:
        names.append(name)
    return names


def list_unread_playlists(state: State) -> list[str]:
    """Return the on-the-go playlist files that have a playlist, but that libgpod doesn't read."""
    full = {name for name, data in state.items() if data and name.startswith(PLAYLIST)}
    return sorted(full - set(list_readable_playlists(state)))


def _playlist_name(number: int) -> str:
    """Return the name of an on-the-go playlist file. The first one has no number."""
    return f"{PLAYLIST}_{number}" if number else PLAYLIST
