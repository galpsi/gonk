"""Find and delete the music files on an iPod."""

from collections.abc import Collection
from contextlib import suppress
from pathlib import Path

from gonk.errors import GonkError
from gonk.gpod import Track
from gonk.ipod_copy import open_ipod
from gonk.ipod_files import sync_folder
from gonk.types import StrPath

MUSIC_FOLDER = "iPod_Control/Music"


def music_file_path(mountpoint: StrPath, track: Track) -> Path:
    """Return where a track's music file is on this computer."""
    return Path(mountpoint, *track.ipod_path.strip(":").split(":"))


def delete_unlisted_files(mountpoint: StrPath, tracks: Collection[Track]) -> list[Path]:
    """Delete tracks' music files, unless the iPod's database lists them.

    Returns the files that may still be there, because deleting them failed or was interrupted. If
    the database can't be read, that is all of them.
    """
    try:
        with open_ipod(mountpoint) as db:
            listed = {_comparable_file(mountpoint, track) for track in db.tracks()}
    except (GonkError, OSError):
        return [music_file_path(mountpoint, track) for track in tracks]
    paths = [
        music_file_path(mountpoint, track)
        for track in tracks
        if track.ipod_path and _comparable_file(mountpoint, track) not in listed
    ]
    deleted: set[Path] = set()
    # After Ctrl+C, the caller still has to hear which files are left.
    with suppress(KeyboardInterrupt):
        for folder in dict.fromkeys(path.parent for path in paths):
            in_folder = [path for path in paths if path.parent == folder]
            deleted |= _delete_from_folder(folder, in_folder, Path(mountpoint, MUSIC_FOLDER))
    return [path for path in paths if path not in deleted]


def _comparable_file(mountpoint: StrPath, track: Track) -> str:
    """Return a track's file in a form to compare, because the iPod's disk ignores case.

    `casefold` would also treat "ß" and "ss" as the same, which the disk doesn't.
    """
    return str(music_file_path(mountpoint, track)).lower()


def _delete_from_folder(folder: Path, paths: list[Path], music_folder: Path) -> set[Path]:
    """Delete files from one folder, and return those that are certain to be gone."""
    gone = {path for path in paths if _delete_music_file(path, music_folder)}
    try:
        sync_folder(folder)
    except FileNotFoundError:
        pass  # without the folder, there is nothing to sync
    except OSError:
        return set()
    return gone


def _delete_music_file(path: Path, music_folder: Path) -> bool:
    """Delete a file in the music folder. Returns whether it is gone, or was already."""
    try:
        # Unlike `is_file`, this doesn't hide a disk that can't be read.
        path.lstat()
        # The path comes from the database, which could point anywhere.
        if not path.resolve().is_relative_to(music_folder.resolve()):
            return False
        path.unlink()
    except FileNotFoundError:
        # Every file seems to be missing if the iPod was unplugged.
        return music_folder.is_dir()
    except OSError:
        return False
    return True
