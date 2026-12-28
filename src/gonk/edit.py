"""Change an iPod's database safely: on a copy, checked, and backed up before it is replaced.

ADR 0003 explains the design.
"""

import os
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

from gonk.backup import (
    DATABASE,
    Backup,
    BackupError,
    State,
    install,
    read_state,
    save_backup,
    write_state,
)
from gonk.device import WRITABLE_GENERATIONS, read_ipod_ids
from gonk.errors import GonkError
from gonk.gpod import Database, TrackChanges, has_other_changes, lost_text
from gonk.ipod_copy import copy_ipod

# Changes an open database, and returns which tracks it meant to add, edit and remove.
Change = Callable[[Database], TrackChanges]


class EditError(GonkError):
    """A change was refused or failed. The message says so if the iPod may already have it."""


def edit(
    mountpoint: str | os.PathLike[str], change: Change, *, dry_run: bool = False
) -> Backup | None:
    """Make a change to an iPod's database, and return a backup of what it replaced.

    With `dry_run`, the change is made and checked, but the iPod is only read, and there is no
    backup. Raises `EditError`, `BackupError`, `DatabaseError` or `OSError` if anything fails.
    """
    current = read_state(mountpoint)
    if DATABASE not in current:
        raise EditError("The iPod has no database. Put one back with gonk restore")
    with TemporaryDirectory(prefix="gonk-") as folder:
        copy_ipod(mountpoint, current, folder)
        new = _change_copy(Path(folder), change)
    if dry_run:
        return None
    ipod_ids = read_ipod_ids(mountpoint)
    backup = save_backup(ipod_ids[0] if ipod_ids else "", current, is_automatic=True)
    try:
        install(mountpoint, new, current)
    except (BackupError, OSError) as error:
        if not _may_have(mountpoint, new):
            raise
        raise EditError(
            f"{error}. The iPod may already have the change. "
            f"What was on it before is backed up as {backup.name}"
        ) from error
    return backup


def _may_have(mountpoint: str | os.PathLike[str], new: State) -> bool:
    """Return whether an iPod has the new database, or can't be read to find out."""
    try:
        return read_state(mountpoint).get(DATABASE) == new[DATABASE]
    except (BackupError, OSError):
        return True


def _change_copy(copy: Path, change: Change) -> State:
    """Change the database in a copy, check the result, and return the new files."""
    with Database.open(copy) as db:
        if db.generation not in WRITABLE_GENERATIONS:
            raise EditError(
                "gonk can only change the 3rd gen, 4th gen and Mini, and this iPod is another "
                "model or doesn't say which one it is"
            )
        if lost := lost_text(read_state(copy)[DATABASE]):
            raise EditError(f"The database has damaged text that would get lost, such as {lost[0]}")
        # Opening the database added the iPod's new plays, so `before` already has them.
        before = db.snapshot()
        changes = change(db)
        intended = db.snapshot()
        db.write()

    # The database now includes the play counts and on-the-go playlists. Keeping their files would
    # count the plays twice.
    new = {DATABASE: read_state(copy)[DATABASE]}
    write_state(copy, new)
    with Database.open(copy) as db:
        written = db.snapshot()
    if has_other_changes(before, written, changes):
        raise EditError(
            "Saving would also alter other tracks or playlists, so the change was not made"
        )
    if written != intended:
        raise EditError("The new database doesn't have the intended changes, so it was not used")
    return new
