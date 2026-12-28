"""Back up an iPod's database to the computer, and put a set of database files on an iPod.

ADR 0003 explains the design.
"""

import hashlib
import json
import os
import re
import shutil
import tempfile
import time
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from gonk.errors import GonkError

DATABASE = "iTunesDB"
DATABASE_START = b"mhbd"
# These refer to tracks by position, so they are only right next to the database they came with.
SIDE_FILES = re.compile(r"Play Counts|OTGPlaylistInfo(_[0-9]+)?")

NEW = ".gonk-new"
OLD = ".gonk-old"

# The contents of an iPod's database files, by file name.
State = dict[str, bytes]


class BackupError(GonkError):
    """A backup couldn't be made, found or put back."""


@dataclass(frozen=True)
class Backup:
    """A backup on the computer. Automatic ones are made just before gonk changes an iPod."""

    folder: Path
    created: float
    is_automatic: bool
    checksums: dict[str, str]

    @property
    def name(self) -> str:
        """The iPod's ID and the backup's own name, such as 0x000A27/2026-12-26_08-02-08."""
        return f"{self.folder.parent.name}/{self.folder.name}"

    @property
    def has_database(self) -> bool:
        """Whether this can be restored. Automatic backups also keep files without a database."""
        return DATABASE in self.checksums


def read_state(mountpoint: str | os.PathLike[str]) -> State:
    """Read an iPod's database files. The database can be missing if the iPod is damaged.

    Raises `BackupError` if this isn't an iPod.
    """
    folder = _itunes_folder(mountpoint)
    if not folder.is_dir():
        raise BackupError(f"There is no iPod at {os.fspath(mountpoint)}")
    return {
        path.name: path.read_bytes()
        for path in sorted(folder.iterdir())
        if path.name == DATABASE or SIDE_FILES.fullmatch(path.name)
    }


def write_state(copy: str | os.PathLike[str], state: State) -> None:
    """Make these the only database files in a copy of an iPod. Never use this on an iPod."""
    folder = _itunes_folder(copy)
    folder.mkdir(parents=True, exist_ok=True)
    for name in read_state(copy).keys() - state.keys():
        (folder / name).unlink()
    for name, data in state.items():
        (folder / name).write_bytes(data)


def save_backup(ipod_id: str, state: State, *, is_automatic: bool = False) -> Backup:
    """Save database files as a new backup, and check the copies.

    Raises `BackupError` if the database is missing or damaged, except for automatic backups,
    which keep whatever is about to be replaced.
    """
    if not is_automatic:
        if DATABASE not in state:
            raise BackupError("The iPod has no database to back up")
        if not state[DATABASE].startswith(DATABASE_START):
            raise BackupError("The iPod's database is damaged, so it was not backed up")
    parent = _all_backups_folder() / (ipod_id or "unidentified")
    parent.mkdir(parents=True, exist_ok=True)
    created = time.time()
    # The folder only gets its real name once it is complete, so half a backup is never listed.
    unfinished = Path(tempfile.mkdtemp(prefix=".unfinished-", dir=parent))
    try:
        for name, data in state.items():
            write_checked(unfinished / name, data)
        checksums = {name: _checksum(data) for name, data in state.items()}
        details = {"created": created, "is_automatic": is_automatic, "checksums": checksums}
        write_checked(unfinished / "backup.json", json.dumps(details, indent=2).encode())
        sync_folder(unfinished)
        folder = unfinished.rename(_free_name(parent, created))
        # The folders above may be new too.
        for path in (parent, *parent.parents[:3]):
            sync_folder(path)
    except BaseException:
        shutil.rmtree(unfinished, ignore_errors=True)
        raise
    return Backup(folder, created, is_automatic, checksums)


def list_backups(ipod_ids: list[str]) -> list[Backup]:
    """Return the backups of the iPod with these IDs, or of every iPod if there are no IDs.

    The newest comes first. Folders that aren't backups are left out.
    """
    backups = []
    for path in _all_backups_folder().glob("*/[!.]*/backup.json"):
        if ipod_ids and path.parent.parent.name not in ipod_ids:
            continue
        with suppress(OSError, ValueError, KeyError, TypeError):
            details = json.loads(path.read_bytes())
            backups.append(
                Backup(
                    folder=path.parent,
                    created=float(details["created"]),
                    is_automatic=bool(details["is_automatic"]),
                    checksums=dict(details["checksums"]),
                )
            )
    return sorted(backups, key=lambda backup: backup.created, reverse=True)


def find_backup(ipod_ids: list[str], name: str | None) -> Backup:
    """Find a backup by name, or the newest one that wasn't made automatically."""
    backups = list_backups(ipod_ids)
    if name is not None:
        for backup in backups:
            if backup.name == name:
                return backup
        raise BackupError(f"This iPod has no backup named {name}")
    if not ipod_ids:
        raise BackupError(
            "This iPod doesn't say which one it is, so gonk can't tell which backups are its own. "
            "Find it with --list, and choose it with --from"
        )
    for backup in backups:
        if not backup.is_automatic:
            return backup
    raise BackupError("There are no backups of this iPod")


def load_state(backup: Backup) -> State:
    """Read a backup's files. Raises `BackupError` if they aren't what was saved."""
    if not backup.has_database:
        raise BackupError(f"The backup {backup.name} has no database")
    state = {}
    for name, checksum in backup.checksums.items():
        if name != DATABASE and not SIDE_FILES.fullmatch(name):
            raise BackupError(f"The backup {backup.name} has an unexpected file: {name}")
        path = backup.folder / name
        data = path.read_bytes() if path.is_file() else b""
        if _checksum(data) != checksum:
            raise BackupError(f"The backup {backup.name} is damaged: {name} has changed")
        state[name] = data
    return state


def install(mountpoint: str | os.PathLike[str], new: State, expected: State) -> None:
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
        if read_state(mountpoint) != expected:
            raise BackupError("The iPod's database changed in the meantime, so gonk left it alone")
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


def _itunes_folder(mountpoint: str | os.PathLike[str]) -> Path:
    """Return the folder that holds an iPod's database."""
    return Path(mountpoint, "iPod_Control/iTunes")


def _all_backups_folder() -> Path:
    """Return the folder that has a folder for each iPod. It may not exist yet."""
    data_home = os.environ.get("XDG_DATA_HOME", "")
    # The XDG specification says to ignore relative paths.
    base = Path(data_home) if os.path.isabs(data_home) else Path.home() / ".local/share"
    return base / "gonk/backups"


def _free_name(parent: Path, created: float) -> Path:
    """Name a backup after the time it was made, with a number if that name is taken."""
    name = time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(created))
    path, number = parent / name, 2
    while path.exists():
        path, number = parent / f"{name}_{number}", number + 1
    return path


def write_checked(path: Path, data: bytes) -> None:
    """Write a file all the way to the disk, then read it back and compare."""
    with path.open("wb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
        # Without this, the check would read the copy in memory instead of the disk.
        os.posix_fadvise(file.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
    if path.read_bytes() != data:
        raise BackupError(f"{path.name} was not written correctly")


def sync_folder(folder: Path) -> None:
    """Make sure renamed files are on the disk, in case the iPod is unplugged."""
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _delete_temporary(folder: Path, suffix: str) -> None:
    """Delete gonk's temporary files with this suffix, also those of an earlier interruption."""
    for path in folder.iterdir():
        name = path.name.removesuffix(suffix)
        if name != path.name and (name == DATABASE or SIDE_FILES.fullmatch(name)):
            path.unlink()


def _checksum(data: bytes) -> str:
    """Return the SHA-256 checksum of some data."""
    return hashlib.sha256(data).hexdigest()
