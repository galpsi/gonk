"""Remove songs from an iPod: take them out of the database, then delete their files.

The files go last, so the database never lists a song that gonk has deleted.
"""

from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from gonk.backup import Backup
from gonk.device import read_ipod_ids
from gonk.edit import edit_database
from gonk.errors import GonkError
from gonk.gpod import Database, Track, TrackChanges
from gonk.ipod_copy import list_unread_playlists, open_ipod
from gonk.ipod_files import read_database_files
from gonk.music_files import delete_unlisted_files
from gonk.songs import comparable_text
from gonk.source_record import RecordError, forget_sources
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

    `playlist_files_not_kept` is the same as in `Added`. `files_left` has the music files that
    may still be on the iPod. There is no backup after a dry run.
    """

    playlist_files_not_kept: list[str]
    files_left: list[Path]
    backup: Backup | None


def find_songs(mountpoint: StrPath, wanted: Mapping[str, str]) -> Found:
    """Find the songs whose fields all have the `wanted` text, such as an artist and an album.

    Upper and lower case and spaces at the ends don't matter. Raises `RemoveError` if `wanted` or
    one of its texts is empty, because an unset variable in a script would then match every song,
    or every untagged one.
    """
    if not wanted:
        raise RemoveError("Choose the songs by artist, album or title")
    if empty := [field for field, text in wanted.items() if not text.strip()]:
        raise RemoveError(f"The {empty[0]} to search for is empty")
    with open_ipod(mountpoint) as db:
        matches = {
            track_id: track
            for track_id, track in db.tracks_by_id().items()
            if all(
                comparable_text(getattr(track, field)) == comparable_text(text)
                for field, text in wanted.items()
            )
        }
    songs = {track_id: track for track_id, track in matches.items() if not track.is_podcast}
    return Found(songs, podcast_count=len(matches) - len(songs))


def remove_songs(mountpoint: StrPath, songs: dict[int, Track], *, dry_run: bool = False) -> Removed:
    """Remove songs that `find_songs` found, and delete their music files.

    With `dry_run`, the change is only checked. Raises `RemoveError`, or any of the errors of
    `edit_database`. If this fails, no music files are deleted.
    """

    def change(db: Database) -> TrackChanges:
        """Remove the songs, if they are still the ones that were found."""
        current = db.tracks_by_id()
        if any(current.get(track_id) != song for track_id, song in songs.items()):
            raise RemoveError("The songs on the iPod changed in the meantime")
        db.remove_tracks(songs.keys())
        return TrackChanges(removed=frozenset(songs))

    playlist_files_not_kept = list_unread_playlists(read_database_files(mountpoint))
    if dry_run:
        edit_database(mountpoint, change, dry_run=True)
        return Removed(playlist_files_not_kept, [], None)
    try:
        backup = edit_database(mountpoint, change)
    except (GonkError, OSError) as error:
        # The new database can already be in place, but it may not be safely on the disk yet.
        # Keeping the files means that either database works.
        raise RemoveError(
            f"{error}. No music files were deleted, so if the songs are no longer listed, "
            "gonk restore brings them back"
        ) from error
    files_left = delete_unlisted_files(mountpoint, songs.values())
    # Entries of songs that are gone do no harm, so this isn't worth a warning.
    with suppress(RecordError):
        forget_sources(read_ipod_ids(mountpoint), songs.keys())
    return Removed(playlist_files_not_kept, files_left, backup)
