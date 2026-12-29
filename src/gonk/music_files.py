"""Find and delete the music files on an iPod."""

from collections.abc import Iterable
from contextlib import suppress
from pathlib import Path

from gonk.errors import GonkError
from gonk.gpod import Track
from gonk.ipod_copy import open_ipod
from gonk.types import StrPath

MUSIC_FOLDER = "iPod_Control/Music"


def on_disk(mountpoint: StrPath, track: Track) -> Path:
    """Return where a track's music file is on this computer."""
    return Path(mountpoint, *track.ipod_path.strip(":").split(":"))


def delete_unlisted(mountpoint: StrPath, tracks: Iterable[Track]) -> None:
    """Delete tracks' music files, unless the iPod's database lists them or can't be read."""
    with suppress(GonkError, OSError):
        with open_ipod(mountpoint) as db:
            listed = {track.ipod_path for track in db.tracks()}
        for track in tracks:
            if track.ipod_path not in listed:
                # One file that can't be deleted shouldn't keep the others.
                with suppress(OSError):
                    on_disk(mountpoint, track).unlink(missing_ok=True)
