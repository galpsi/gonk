"""Show the playlists of an iPod, and put songs that are already on it in them."""

from collections.abc import Mapping
from dataclasses import dataclass

from gonk.backup import Backup
from gonk.edit import edit_database
from gonk.errors import GonkError
from gonk.gpod import Database, Playlist, PlaylistAddition, Track, TrackChanges
from gonk.ipod_copy import list_unread_playlists, open_ipod
from gonk.ipod_files import read_database_files
from gonk.songs import comparable_text, storable_text
from gonk.types import StrPath


class PlaylistError(GonkError):
    """A playlist couldn't be found or changed."""


@dataclass(frozen=True)
class PlaylistContents:
    """A playlist and its songs, in order."""

    playlist: Playlist
    songs: list[Track]


@dataclass(frozen=True)
class AddedToPlaylist:
    """What `add_songs_to_playlist` did, or would do.

    `songs` has the songs that were added, in order. `already_there_count` says how many others
    the playlist already had. `playlist_files_not_kept` is the same as in `Added`. There is no
    backup if nothing changed.
    """

    playlist_name: str
    is_new_playlist: bool
    songs: list[Track]
    already_there_count: int
    playlist_files_not_kept: list[str]
    backup: Backup | None


def read_playlists_called(mountpoint: StrPath, name: str) -> list[PlaylistContents]:
    """Return the playlists with this name and their songs, without changing the iPod.

    Raises `PlaylistError` if there are none.
    """
    with open_ipod(mountpoint) as db:
        playlists = _playlists_called(db, name)
        tracks = db.tracks_by_id()
    if not playlists:
        raise PlaylistError(f"The iPod has no playlist called {name}")
    return [
        PlaylistContents(playlist, [tracks[track_id] for track_id in playlist.track_ids])
        for playlist in playlists
    ]


def add_songs_to_playlist(
    mountpoint: StrPath, name: str, songs: Mapping[int, Track], *, dry_run: bool = False
) -> AddedToPlaylist:
    """Add songs that `find_songs` found to the end of a playlist, sorted by artist and album.

    The playlist is created if the iPod doesn't have it. Songs that it already has are skipped.
    Raises `PlaylistError`, or any of the errors of `edit_database`.
    """
    name = storable_text(name).strip()
    if not name:
        raise PlaylistError("The playlist needs a name")
    with open_ipod(mountpoint) as db:
        playlist = _find_playlist(db, name)
    ids_already_there = playlist.track_ids if playlist else ()
    sorted_ids = sorted(songs, key=lambda track_id: _sort_key(songs[track_id]))
    new_ids = tuple(track_id for track_id in sorted_ids if track_id not in ids_already_there)

    def change(db: Database) -> TrackChanges:
        """Add the songs, if they and the playlist are still the same."""
        current_tracks = db.tracks_by_id()
        current_playlist = _find_playlist(db, name)
        songs_changed = any(current_tracks.get(track_id) != songs[track_id] for track_id in new_ids)
        if songs_changed or current_playlist != playlist:
            raise PlaylistError("The songs or playlists on the iPod changed in the meantime")
        playlist_id = current_playlist.playlist_id if current_playlist else db.create_playlist(name)
        db.add_to_playlist(playlist_id, new_ids)
        return TrackChanges(added_to_playlist=PlaylistAddition(playlist_id, new_ids))

    playlist_files_not_kept: list[str] = []
    backup = None
    if new_ids:
        playlist_files_not_kept = list_unread_playlists(read_database_files(mountpoint))
        backup = edit_database(mountpoint, change, dry_run=dry_run)
    return AddedToPlaylist(
        playlist_name=playlist.name if playlist else name,
        is_new_playlist=playlist is None,
        songs=[songs[track_id] for track_id in new_ids],
        already_there_count=len(songs) - len(new_ids),
        playlist_files_not_kept=playlist_files_not_kept,
        backup=backup,
    )


def _find_playlist(db: Database, name: str) -> Playlist | None:
    """Return the playlist with this name, or None if there is none.

    Raises `PlaylistError` if several playlists have the name, or if songs can't be added to the
    playlist.
    """
    matches = _playlists_called(db, name)
    if not matches:
        return None
    if len(matches) > 1:
        raise PlaylistError(f"The iPod has {len(matches)} playlists called {name}")
    [playlist] = matches
    if playlist.is_smart:
        raise PlaylistError(f"{playlist.name} is a smart playlist, which chooses its own songs")
    if playlist.is_podcast:
        raise PlaylistError(f"{playlist.name} is the playlist for podcasts")
    return playlist


def _playlists_called(db: Database, name: str) -> list[Playlist]:
    """Return the playlists with this name. Upper and lower case don't matter.

    The library playlist has the iPod's name, so it doesn't count.
    """
    wanted_name = comparable_text(storable_text(name))
    return [
        playlist
        for playlist in db.playlists()
        if not playlist.is_master and comparable_text(playlist.name) == wanted_name
    ]


def _sort_key(song: Track) -> tuple[str, str, int, int, str]:
    """Return what songs are sorted by: artist, album, disc and track number, then title."""
    return (
        comparable_text(song.artist),
        comparable_text(song.album),
        song.disc_number or 1,
        song.track_number,
        comparable_text(song.title),
    )
