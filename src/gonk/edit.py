"""Change an iPod's database safely: on a copy, checked, and backed up before it is replaced.

ADR 0003 explains the design.
"""

import os
import shutil
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

from gonk.backup import (
    DATABASE,
    Backup,
    State,
    install,
    read_state,
    save_backup,
    write_state,
)
from gonk.device import DEVICE_FOLDER, WRITABLE_GENERATIONS, read_ipod_ids
from gonk.gpod import Database, TrackChanges, has_other_changes, lost_text

# Changes an open database, and returns which tracks it meant to add, edit and remove.
Change = Callable[[Database], TrackChanges]


class EditError(Exception):
    """A change was refused, and the iPod is as it was."""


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
        _copy_ipod(Path(mountpoint), current, Path(folder))
        new = _change_copy(Path(folder), change)
    if dry_run:
        return None
    ipod_ids = read_ipod_ids(mountpoint)
    backup = save_backup(ipod_ids[0] if ipod_ids else "", current, is_automatic=True)
    install(mountpoint, new, current)
    return backup


def _copy_ipod(mountpoint: Path, state: State, copy: Path) -> None:
    """Make a folder that libgpod takes for the iPod, without the music."""
    write_state(copy, state)
    if (mountpoint / DEVICE_FOLDER).is_dir():
        shutil.copytree(mountpoint / DEVICE_FOLDER, copy / DEVICE_FOLDER)


def _change_copy(copy: Path, change: Change) -> State:
    """Change the database in a copy, check the result, and return the new files.

    libgpod adds the play counts and on-the-go playlists to the database, so the database is the
    only new file.
    """
    with Database.open(copy) as db:
        if db.generation not in WRITABLE_GENERATIONS:
            raise EditError(
                "gonk can only change the 3rd gen, 4th gen and Mini, and this iPod is another "
                "model or doesn't say which one it is"
            )
        if lost := lost_text(read_state(copy)[DATABASE]):
            raise EditError(f"The database has damaged text that would get lost, such as {lost[0]}")
        before = db.snapshot()
        changes = change(db)
        intended = db.snapshot()
        db.write()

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
