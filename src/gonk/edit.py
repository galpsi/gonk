"""Change an iPod's database safely: on a copy, checked, and backed up before it is replaced.

ADR 0003 explains the design.
"""

from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

from gonk.backup import Backup, delete_old_backups, save_backup
from gonk.device import WRITABLE_GENERATIONS, read_ipod_ids
from gonk.errors import GonkError
from gonk.gpod import Database, TrackChanges, find_lost_text, has_other_changes
from gonk.ipod_copy import copy_ipod
from gonk.ipod_files import (
    DATABASE,
    IpodFileError,
    State,
    read_database_files,
    replace_database_files,
    write_database_files,
)
from gonk.types import StrPath

# Changes an open database, and returns which tracks it meant to add, edit and remove.
Change = Callable[[Database], TrackChanges]


class EditError(GonkError):
    """A change was refused or failed. The message says so if the iPod may already have it."""


def edit_database(mountpoint: StrPath, change: Change, *, dry_run: bool = False) -> Backup | None:
    """Make a change to an iPod's database, and return a backup of what it replaced.

    With `dry_run`, the change is made and checked, but the iPod is only read, and there is no
    backup. Raises `EditError`, `IpodFileError`, `DatabaseError` or `OSError` if anything fails.
    """
    current = read_database_files(mountpoint)
    if DATABASE not in current:
        raise EditError("The iPod has no database. Put one back with gonk restore")
    with TemporaryDirectory(prefix="gonk-") as folder:
        copy_ipod(mountpoint, current, folder)
        new = _change_database_copy(Path(folder), change)
    if dry_run:
        return None
    ipod_ids = read_ipod_ids(mountpoint)
    backup = save_backup(ipod_ids, current, is_automatic=True)
    try:
        replace_database_files(mountpoint, new, current)
    except (IpodFileError, OSError) as error:
        if not _may_have_new_database(mountpoint, new):
            raise
        raise EditError(
            f"{error}. The iPod may already have the change. "
            f"What was on it before is backed up as {backup.name}"
        ) from error
    delete_old_backups(ipod_ids)
    return backup


def _may_have_new_database(mountpoint: StrPath, new: State) -> bool:
    """Return whether an iPod has the new database, or can't be read to find out."""
    try:
        return read_database_files(mountpoint).get(DATABASE) == new[DATABASE]
    except (IpodFileError, OSError):
        return True


def _change_database_copy(copy: Path, change: Change) -> State:
    """Change the database in a copy, check the result, and return the new files."""
    with Database.open(copy) as db:
        if db.generation not in WRITABLE_GENERATIONS:
            raise EditError(
                "gonk can only change the 3rd gen, 4th gen and Mini, and this iPod is another "
                "model or doesn't say which one it is"
            )
        if lost := find_lost_text(read_database_files(copy)[DATABASE]):
            raise EditError(f"The database has damaged text that would get lost, such as {lost[0]}")
        # Opening the database added the iPod's new plays, so `before` already has them.
        before = db.snapshot()
        changes = change(db)
        intended = db.snapshot()
        db.write()

    # The database now includes the play counts and on-the-go playlists. Keeping their files would
    # count the plays twice.
    new = {DATABASE: read_database_files(copy)[DATABASE]}
    write_database_files(copy, new)
    with Database.open(copy) as db:
        written = db.snapshot()
    if has_other_changes(before, written, changes):
        raise EditError(
            "Saving would also alter other tracks or playlists, or more than a song's tags, "
            "so the change was not made"
        )
    if written != intended:
        raise EditError("The new database doesn't have the intended changes, so it was not used")
    return new
