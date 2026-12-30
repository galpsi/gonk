"""Read and replace the database files on an iPod: the database, play counts and playlists.

ADR 0003 explains the design.
"""

import os
import re
from contextlib import suppress
from pathlib import Path

from gonk.errors import GonkError
from gonk.types import StrPath

DATABASE = "iTunesDB"
# These refer to tracks by position, so they are only right next to the database they came with.
SIDE_FILES = re.compile(r"Play Counts|OTGPlaylistInfo(_[0-9]+)?")

NEW = ".gonk-new"
OLD = ".gonk-old"

# The contents of an iPod's database files, by file name.
State = dict[str, bytes]


class IpodFileError(GonkError):
    """An iPod's files weren't as expected, or a file wasn't written correctly."""


def read_database_files(mountpoint: StrPath) -> State:
    """Read an iPod's database files. The database can be missing if the iPod is damaged.

    Raises `IpodFileError` if this isn't an iPod.
    """
    folder = _itunes_folder(mountpoint)
    if not folder.is_dir():
        raise IpodFileError(f"There is no iPod at {os.fspath(mountpoint)}")
    return {
        path.name: path.read_bytes()
        for path in sorted(folder.iterdir())
        if path.name == DATABASE or SIDE_FILES.fullmatch(path.name)
    }


def write_database_files(copy: StrPath, state: State) -> None:
    """Make these the only database files in a copy of an iPod. Never use this on an iPod."""
    folder = _itunes_folder(copy)
    folder.mkdir(parents=True, exist_ok=True)
    for name in read_database_files(copy).keys() - state.keys():
        (folder / name).unlink()
    for name, data in state.items():
        (folder / name).write_bytes(data)


def replace_database_files(mountpoint: StrPath, new: State, expected: State) -> None:
    """Replace an iPod's database files, which must still be the `expected` ones.

    If this fails before the new database is in place, the old files are put back. If it fails
    after that, the iPod has the new database, but may be missing its play counts.
    """
    folder = _itunes_folder(mountpoint)
    moved_aside: list[str] = []
    try:
        # Everything that can run out of space happens before anything is replaced.
        for name, data in new.items():
            write_checked(folder / (name + NEW), data)
        if read_database_files(mountpoint) != expected:
            raise IpodFileError(
                "The iPod's database changed in the meantime, so gonk left it alone"
            )
        try:
            for name in expected.keys() - {DATABASE}:
                (folder / name).rename(folder / (name + OLD))
                moved_aside.append(name)
            # FAT32 can write renames in any order, so the syncs keep the old play counts from
            # ending up next to the new database if the iPod is unplugged.
            sync_folder(folder)
            (folder / (DATABASE + NEW)).replace(folder / DATABASE)
        except BaseException:
            for name in moved_aside:
                with suppress(OSError):
                    (folder / (name + OLD)).rename(folder / name)
            raise
        sync_folder(folder)
        _delete_temporary(folder, OLD)
        for name in new.keys() - {DATABASE}:
            (folder / (name + NEW)).replace(folder / name)
        sync_folder(folder)
    finally:
        # Files that couldn't be put back keep their temporary name, so they aren't lost.
        with suppress(OSError):
            _delete_temporary(folder, NEW)


def write_checked(path: Path, data: bytes) -> None:
    """Write a file all the way to the disk, then read it back and compare."""
    with path.open("wb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
        # Without this, the check would read the copy in memory instead of the disk.
        os.posix_fadvise(file.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
    if path.read_bytes() != data:
        raise IpodFileError(f"{path.name} was not written correctly")


def sync_folder(folder: Path) -> None:
    """Make sure renamed files are on the disk, in case the iPod is unplugged."""
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _itunes_folder(mountpoint: StrPath) -> Path:
    """Return the folder that holds an iPod's database."""
    return Path(mountpoint, "iPod_Control/iTunes")


def _delete_temporary(folder: Path, suffix: str) -> None:
    """Delete gonk's temporary files with this suffix, also those of an earlier interruption."""
    for path in folder.iterdir():
        name = path.name.removesuffix(suffix)
        if name != path.name and (name == DATABASE or SIDE_FILES.fullmatch(name)):
            path.unlink()
