"""Remove songs from an iPod: take them out of the database, then delete their files.

The files go last, so the database never lists a song that gonk has deleted.
"""

import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from gonk.backup import Backup
from gonk.edit import edit
from gonk.errors import GonkError
from gonk.gpod import Database, Track, TrackChanges
from gonk.ipod_copy import open_ipod, unread_playlists
from gonk.ipod_files import read_state
from gonk.music_files import delete_unlisted
from gonk.types import StrPath


class RemoveError(GonkError):
    """Songs couldn't be removed from an iPod."""


@dataclass(frozen=True)
class Found:
    """The songs that match a search, by `dbid`, and how many podcasts match it too."""

    songs: dict[int, Track]
    podcast_count: int


@dataclass(frozen=True)
class Removed:
    """What `remove_songs` did, or would do.

    `left_out` is the same as in `Added`. `files_left` has the music files that may still
    be on the iPod. There is no backup after a dry run.
    """

    left_out: list[str]
    files_left: list[Path]
    backup: Backup | None


def find_songs(mountpoint: StrPath, wanted: Mapping[str, str]) -> Found:
    """Find the songs whose fields all have the `wanted` text, such as an artist and an album.

    Upper and lower case don't matter. Raises `RemoveError` if `wanted` or one of its texts is
    empty, because an unset variable in a script would then match every song, or every untagged one.
    """
    if not wanted:
        raise RemoveError("Choose the songs by artist, album or title")
    if empty := [field for field, text in wanted.items() if not text]:
        raise RemoveError(f"The {empty[0]} to search for is empty")
    with open_ipod(mountpoint) as db:
        matches = {
            track_id: track
            for track_id, track in db.tracks_by_id().items()
            if all(_same_text(getattr(track, field), text) for field, text in wanted.items())
        }
    songs = {track_id: track for track_id, track in matches.items() if not track.is_podcast}
    return Found(songs, podcast_count=len(matches) - len(songs))


def remove_songs(mountpoint: StrPath, songs: dict[int, Track], *, dry_run: bool = False) -> Removed:
    """Remove songs that `find_songs` found, and delete their music files.

    With `dry_run`, the change is only checked. Raises `RemoveError`, or any of the errors of
    `edit`. If this fails, no music files are deleted.
    """

    def change(db: Database) -> TrackChanges:
        """Remove the songs, if they are still the ones that were found."""
        current = db.tracks_by_id()
        if any(current.get(track_id) != song for track_id, song in songs.items()):
            raise RemoveError("The songs on the iPod changed in the meantime")
        db.remove_tracks(songs.keys())
        return TrackChanges(removed=frozenset(songs))

    left_out = unread_playlists(read_state(mountpoint))
    if dry_run:
        edit(mountpoint, change, dry_run=True)
        return Removed(left_out, [], None)
    try:
        backup = edit(mountpoint, change)
    except (GonkError, OSError) as error:
        # The new database can already be in place, but it may not be safely on the disk yet.
        # Keeping the files means that either database works.
        raise RemoveError(
            f"{error}. No music files were deleted, so if the songs are no longer listed, "
            "gonk restore brings them back"
        ) from error
    return Removed(left_out, delete_unlisted(mountpoint, songs.values()), backup)


def _same_text(text: str, other: str) -> bool:
    """Compare text, ignoring case and whether accents are separate characters."""
    return _comparable(text) == _comparable(other)


def _comparable(text: str) -> str:
    """Return text in the form that `_same_text` compares."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", text).casefold())
