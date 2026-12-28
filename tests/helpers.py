"""Things that several test files need."""

import errno
from collections.abc import Callable
from pathlib import Path
from typing import Any

from gonk.gpod import Database
from gonk.gpod.snapshot import Snapshot
from gonk.ipod_files import State

ITUNES = "iPod_Control/iTunes"
# The contents of an iPod's database folder before and after a change.
OLD: State = {"iTunesDB": b"mhbd old", "Play Counts": b"old plays", "OTGPlaylistInfo": b"old list"}
NEW: State = {
    "iTunesDB": b"mhbd new",
    "Play Counts": b"new plays",
    "OTGPlaylistInfo_1": b"new list",
}


def files_in(folder: Path) -> dict[Path, tuple[bytes, int]]:
    """Map every file under a folder to its contents and modification time."""
    return {
        path: (path.read_bytes(), path.stat().st_mtime_ns)
        for path in folder.rglob("*")
        if path.is_file()
    }


def snapshot(mountpoint: Path) -> Snapshot:
    """Return what is in an iPod's database."""
    with Database.open(mountpoint) as db:
        return db.snapshot()


def playlist_file(position: int) -> bytes:
    """Return an on-the-go playlist file with one track."""
    return b"mhpo" + b"".join(n.to_bytes(4, "little") for n in (20, 4, 1, 0, position))


def put(mountpoint: Path, state: State) -> None:
    """Make these the only files in an iPod's database folder."""
    folder = mountpoint / ITUNES
    folder.mkdir(parents=True, exist_ok=True)
    for path in folder.iterdir():
        path.unlink()
    for name, data in state.items():
        (folder / name).write_bytes(data)


def names(mountpoint: Path) -> set[str]:
    """Return the names of the files in an iPod's database folder."""
    return {path.name for path in (mountpoint / ITUNES).iterdir()}


def fail_on_call(number: int, function: Callable[..., Any]) -> Callable[..., Any]:
    """Wrap a function so that one of its calls fails, as if the iPod were unplugged."""
    calls = 0

    def wrapper(*args: Any, **kwargs: Any) -> Any:
        """Count the call, and fail if it is the chosen one."""
        nonlocal calls
        calls += 1
        if calls == number:
            raise OSError(errno.EIO, "Input/output error")
        return function(*args, **kwargs)

    return wrapper
