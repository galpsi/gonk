"""Update the tags of songs that are already on an iPod, for example after a mapping change.

ADR 0006 explains how songs are matched with their music files.
"""

from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass, replace

from gonk.backup import Backup
from gonk.device import read_ipod_ids
from gonk.edit import edit_database
from gonk.errors import GonkError
from gonk.gpod import Database, Track, TrackChanges
from gonk.ipod_copy import list_unread_playlists, open_ipod
from gonk.ipod_files import read_database_files
from gonk.mapping import MappingError, TagMapping
from gonk.matching import Matches, list_music_files, match_songs
from gonk.songs import tags_for_ipod
from gonk.source_record import (
    RecordError,
    Source,
    SourceRecord,
    read_record,
    remember_sources,
)
from gonk.types import Progress, StrPath


class UpdateError(GonkError):
    """The songs on an iPod couldn't be updated."""


@dataclass(frozen=True)
class UpdatedSong:
    """A song before and after its tags changed."""

    before: Track
    after: Track


@dataclass(frozen=True)
class Updated:
    """What `update_songs` did, or would do.

    `matches` says which songs have a music file, and why others don't.
    `playlist_files_not_kept` and `not_recorded` are the same as in `Added`. There is no backup if
    nothing changed.
    """

    songs: list[UpdatedSong]
    matches: Matches
    playlist_files_not_kept: list[str]
    backup: Backup | None
    not_recorded: str


def update_songs(
    mountpoint: StrPath,
    paths: Iterable[str],
    mapping: TagMapping,
    old_mappings: Iterable[TagMapping] = (),
    *,
    dry_run: bool = False,
    progress: Progress | None = None,
) -> Updated:
    """Give the songs on an iPod the tags that `mapping` makes from their music files.

    `paths` are files and folders to search for songs whose music file gonk doesn't know. They are
    compared under `mapping`, `old_mappings`, every mapping that was used on this iPod before, and
    the default one. `progress` is called after reading each file. Raises `UpdateError`, or any of
    the errors of `list_music_files` and `edit_database`.
    """
    music_files = list_music_files(paths)
    ipod_ids = read_ipod_ids(mountpoint)
    record, not_recorded = SourceRecord(), ""
    try:
        record = read_record(ipod_ids)
    except RecordError as error:
        not_recorded = str(error)
    with open_ipod(mountpoint) as db:
        songs = {
            track_id: track for track_id, track in db.tracks_by_id().items() if not track.is_podcast
        }
    given_mappings = [*old_mappings, mapping]
    # Other programs mostly copy the tags as they are, like the default mapping.
    known_mappings = [*given_mappings, *_load_recorded_mappings(record), TagMapping({})]
    matches = match_songs(songs, record.sources, music_files, known_mappings, progress)

    updated_tracks = {
        track_id: replace(songs[track_id], **tags_for_ipod(mapping, file.tags))
        for track_id, file in matches.files.items()
    }
    changed_tracks = {
        track_id: track for track_id, track in updated_tracks.items() if track != songs[track_id]
    }

    # The matches are right even if changing the tags fails, so they are recorded first.
    if not dry_run and matches.files:
        sources = {
            track_id: Source(file.path, file.length_ms) for track_id, file in matches.files.items()
        }
        try:
            remember_sources(ipod_ids, sources, given_mappings)
        except RecordError as error:
            not_recorded = str(error)

    def change_tags(db: Database) -> TrackChanges:
        """Change the tags, if the songs are still the ones that were matched."""
        current_tracks = db.tracks_by_id()
        if any(current_tracks.get(track_id) != songs[track_id] for track_id in changed_tracks):
            raise UpdateError("The songs on the iPod changed in the meantime")
        db.change_tags(changed_tracks)
        return TrackChanges(edited=frozenset(changed_tracks))

    playlist_files_not_kept: list[str] = []
    backup = None
    if changed_tracks:
        playlist_files_not_kept = list_unread_playlists(read_database_files(mountpoint))
        backup = edit_database(mountpoint, change_tags, dry_run=dry_run)
    return Updated(
        songs=[
            UpdatedSong(before=songs[track_id], after=changed_tracks[track_id])
            for track_id in songs
            if track_id in changed_tracks
        ],
        matches=matches,
        playlist_files_not_kept=playlist_files_not_kept,
        backup=backup,
        not_recorded=not_recorded,
    )


def _load_recorded_mappings(record: SourceRecord) -> list[TagMapping]:
    """Return the mappings that were used on an iPod before."""
    mappings = []
    for scripts in record.mappings:
        # A script from a newer version of gonk may not work in this one.
        with suppress(MappingError):
            mappings.append(TagMapping(scripts))
    return mappings
