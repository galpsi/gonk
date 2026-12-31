"""Save backups of an iPod's database on the computer, and find them again.

ADR 0003 explains the design.
"""

import hashlib
import json
import logging
import shutil
import tempfile
import time
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from gonk.errors import GonkError
from gonk.folders import gonk_folder
from gonk.ipod_files import DATABASE, SIDE_FILES, State, sync_folder, write_checked

DATABASE_START = b"mhbd"
NEWEST_BACKUPS_KEPT = 20

logger = logging.getLogger(__name__)


class BackupError(GonkError):
    """A backup couldn't be made, found or read."""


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


def save_backup(ipod_ids: list[str], state: State, *, is_automatic: bool = False) -> Backup:
    """Save database files as a new backup of the iPod with these IDs, and check the copies.

    Raises `BackupError` if the database is missing or damaged, except for automatic backups,
    which keep whatever is about to be replaced.
    """
    if not is_automatic:
        if DATABASE not in state:
            raise BackupError("The iPod has no database to back up")
        if not state[DATABASE].startswith(DATABASE_START):
            raise BackupError("The iPod's database is damaged, so it was not backed up")
    parent = _all_backups_folder() / (ipod_ids[0] if ipod_ids else "unidentified")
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
        folder = unfinished.rename(_choose_unused_name(parent, created))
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


def delete_old_backups(ipod_ids: list[str]) -> None:
    """Delete an iPod's automatic backups, except the newest 20 and the oldest.

    The oldest is the closest to how the iPod was before gonk changed it. If a backup can't be
    deleted, this only logs a warning, because the iPod has been changed successfully by then.
    """
    # Without an ID, the backups could belong to different iPods.
    if not ipod_ids:
        return
    automatic_backups = [
        backup for backup in list_backups(ipod_ids) if backup.is_automatic and backup.has_database
    ]
    for backup in automatic_backups[NEWEST_BACKUPS_KEPT:-1]:
        try:
            shutil.rmtree(backup.folder)
        except OSError as error:
            logger.warning("Could not delete the old backup %s: %s", backup.name, error.strerror)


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


def load_backup_files(backup: Backup) -> State:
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


def _all_backups_folder() -> Path:
    """Return the folder that has a folder for each iPod. It may not exist yet."""
    return gonk_folder("XDG_DATA_HOME", ".local/share") / "backups"


def _choose_unused_name(parent: Path, created: float) -> Path:
    """Name a backup after the time it was made, with a number if that name is taken."""
    name = time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(created))
    path, number = parent / name, 2
    while path.exists():
        path, number = parent / f"{name}_{number}", number + 1
    return path


def _checksum(data: bytes) -> str:
    """Return the SHA-256 checksum of some data."""
    return hashlib.sha256(data).hexdigest()
