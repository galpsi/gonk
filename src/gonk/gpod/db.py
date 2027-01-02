"""Read and write an iPod's database through libgpod.

Everything returned to callers is a copy, so it stays valid after the database is closed.
"""

import os
import time
from collections.abc import Collection, Iterable, Mapping
from ctypes import POINTER, byref, cast
from dataclasses import dataclass, field
from types import TracebackType
from typing import Any, Self

from gonk.gpod._lib import load_libraries
from gonk.gpod.errors import DatabaseError
from gonk.gpod.snapshot import TAG_FIELDS, Snapshot, take_snapshot
from gonk.gpod.structs import GError, Itdb_Playlist, Itdb_Track
from gonk.gpod.values import copy_text, list_addresses
from gonk.types import StrPath

MASTER_PLAYLIST_TYPE = 1  # ITDB_PL_TYPE_MPL in itdb.h
MEDIA_TYPE_AUDIO = 1  # ITDB_MEDIATYPE_AUDIO
MEDIA_TYPE_PODCAST = 4  # ITDB_MEDIATYPE_PODCAST
NO_ARTWORK = 2
# In seconds since 1970. The database has 32 bits for the seconds since 1904, in local time.
LATEST_DATE = 2**32 - 2_082_844_800 - 24 * 60 * 60


@dataclass(frozen=True)
class Track:
    """A copy of one track's tags and file details. Unset text is empty, and unset numbers are 0."""

    title: str
    artist: str
    album: str
    album_artist: str
    genre: str
    composer: str
    comment: str
    grouping: str
    sort_title: str
    sort_artist: str
    sort_album: str
    sort_album_artist: str
    sort_composer: str
    compilation: bool
    year: int
    track_number: int
    track_total: int
    disc_number: int
    disc_total: int
    ipod_path: str
    length_ms: int
    bitrate_kbps: int
    size_bytes: int
    is_podcast: bool


@dataclass(frozen=True)
class NewTrack(Track):
    """A track to add, with the details that only `Database.add_track` needs.

    `file_type` is the name iTunes has for the format, and `modified` is in seconds since 1970.
    """

    file_type: str
    is_variable_bitrate: bool
    sample_rate: int
    modified: int


@dataclass(frozen=True)
class Playlist:
    """A copy of one playlist, with the `dbid`s of its tracks.

    The master playlist holds the whole library.
    """

    # libgpod gives on-the-go playlists another ID each time, until the database is written.
    playlist_id: int = field(compare=False)
    name: str
    is_master: bool
    is_smart: bool
    is_podcast: bool
    track_ids: tuple[int, ...]


class Database:
    """An open iPod database. Use `Database.open()` in a `with` block."""

    def __init__(self, itdb: Any) -> None:
        """Take ownership of a parsed `Itdb_iTunesDB` pointer, which `close()` frees."""
        self._itdb = itdb

    @classmethod
    def open(cls, mountpoint: StrPath) -> Self:
        """Open the database of the iPod mounted at `mountpoint`.

        The iPod keeps new plays, ratings and on-the-go playlists in files of their own. libgpod
        adds them to the open database, but the iPod's files only change on `write`.

        Raises `DatabaseError` if it is missing, invalid, or only partly readable.
        """
        libs = load_libraries()
        error = POINTER(GError)()
        itdb = libs.gpod.itdb_parse(os.fsencode(mountpoint), byref(error))
        if itdb and not error:
            return cls(itdb)
        if itdb:
            # Don't read or free the error: libgpod can leave it pointing at freed memory.
            cls(itdb).close()
            raise DatabaseError(f"The iPod database at {mountpoint} is corrupt")

        # libgpod gives no reason when the file is empty or doesn't start like an iTunesDB.
        message = "the file is not a valid iTunesDB"
        if error:
            message = copy_text(error.contents.message)
            libs.glib.g_error_free(error)
        raise DatabaseError(f"Could not read the iPod database at {mountpoint}: {message}")

    def close(self) -> None:
        """Free the database. Closing it again does nothing."""
        if self._itdb:
            load_libraries().gpod.itdb_free(self._itdb)
            self._itdb = None

    def __enter__(self) -> Self:
        """Return the database for use in a `with` block."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close the database when the `with` block ends."""
        self.close()

    @property
    def name(self) -> str:
        """The iPod's name, which is stored as the name of its master playlist."""
        master = load_libraries().gpod.itdb_playlist_mpl(self._open_itdb())
        return copy_text(master.contents.name) if master else ""

    def tracks(self) -> list[Track]:
        """Return every track on the iPod, in database order."""
        return list(self._tracks_by_address().values())

    def tracks_by_id(self) -> dict[int, Track]:
        """Return every track on the iPod by its `dbid`, which stays the same when it is written.

        Raises `DatabaseError` if two tracks have the same `dbid`.
        """
        tracks_by_address = self._tracks_by_address()
        tracks_by_id = {
            cast(address, POINTER(Itdb_Track)).contents.dbid: track
            for address, track in tracks_by_address.items()
        }
        if len(tracks_by_id) != len(tracks_by_address):
            raise DatabaseError("Two tracks in the iPod database have the same ID")
        return tracks_by_id

    def playlists(self) -> list[Playlist]:
        """Return every playlist, including the master playlist."""
        playlists = []
        for address in list_addresses(self._open_itdb().contents.playlists):
            playlist = cast(address, POINTER(Itdb_Playlist)).contents
            playlists.append(
                Playlist(
                    playlist_id=playlist.id,
                    name=copy_text(playlist.name),
                    is_master=playlist.type == MASTER_PLAYLIST_TYPE,
                    is_smart=bool(playlist.is_spl),
                    is_podcast=bool(playlist.podcastflag),
                    track_ids=tuple(
                        cast(member, POINTER(Itdb_Track)).contents.dbid
                        for member in list_addresses(playlist.members)
                    ),
                )
            )
        return playlists

    @property
    def generation(self) -> int:
        """The kind of iPod, as an `Itdb_IpodGeneration` from itdb.h, or 0 if it is unknown."""
        info = load_libraries().gpod.itdb_device_get_ipod_info(self._open_itdb().contents.device)
        return int(info.contents.ipod_generation) if info else 0

    def snapshot(self) -> Snapshot:
        """Copy everything a write has to keep, to compare it with later.

        Raises `DatabaseError` if tracks can't be told apart by their `dbid`, or if a playlist has
        a track that isn't in the database.
        """
        return take_snapshot(self._open_itdb().contents)

    def add_track(self, new: NewTrack) -> int:
        """Add a track to the library, and return its `dbid`. This doesn't copy the music file."""
        libs = load_libraries()
        itdb = self._open_itdb()
        library = libs.gpod.itdb_playlist_mpl(itdb)
        if not library:
            raise DatabaseError("The iPod database has no library playlist")
        track = libs.gpod.itdb_track_new()
        for name, value in _c_field_values(new).items():
            _set_field(track.contents, name, value)
        libs.gpod.itdb_track_add(itdb, track, -1)
        libs.gpod.itdb_playlist_add_track(library, track, -1)
        return int(track.contents.dbid)

    def change_tags(self, tracks: Mapping[int, Track]) -> None:
        """Give the tracks with these `dbid`s the tags of these copies.

        Other differences, such as the length, are ignored. Raises `DatabaseError` if a track
        doesn't exist.
        """
        found = set()
        for address in list_addresses(self._open_itdb().contents.tracks):
            track = cast(address, POINTER(Itdb_Track)).contents
            if new := tracks.get(track.dbid):
                found.add(track.dbid)
                for name, c_name in TAG_FIELDS.items():
                    _set_field(track, c_name, getattr(new, name))
        if found != tracks.keys():
            raise DatabaseError("A track to change isn't in the iPod database")

    def remove_tracks(self, track_ids: Collection[int]) -> None:
        """Remove the tracks with these `dbid`s from the library and every playlist.

        This doesn't delete the music files. Raises `DatabaseError` if a track doesn't exist.
        """
        gpod = load_libraries().gpod
        itdb = self._open_itdb().contents
        removed = {
            address
            for address in list_addresses(itdb.tracks)
            if cast(address, POINTER(Itdb_Track)).contents.dbid in track_ids
        }
        if len(removed) != len(track_ids):
            raise DatabaseError("A track to remove isn't in the iPod database")
        for playlist_address in list_addresses(itdb.playlists):
            playlist = cast(playlist_address, POINTER(Itdb_Playlist))
            # A playlist can have a track more than once, and each call removes one entry.
            entries = [
                entry for entry in list_addresses(playlist.contents.members) if entry in removed
            ]
            for entry in entries:
                gpod.itdb_playlist_remove_track(playlist, cast(entry, POINTER(Itdb_Track)))
        for address in removed:
            gpod.itdb_track_remove(cast(address, POINTER(Itdb_Track)))

    def create_playlist(self, name: str) -> int:
        """Create an empty playlist after the others, and return its ID."""
        gpod = load_libraries().gpod
        playlist = gpod.itdb_playlist_new(name.encode(), False)
        gpod.itdb_playlist_add(self._open_itdb(), playlist, -1)
        return int(playlist.contents.id)

    def add_to_playlist(self, playlist_id: int, track_ids: Iterable[int]) -> None:
        """Add the tracks with these `dbid`s to the end of a playlist, in this order.

        Raises `DatabaseError` if the playlist or a track doesn't exist, or if several playlists
        have this ID.
        """
        gpod = load_libraries().gpod
        playlist = self._find_playlist(playlist_id)
        tracks = {}
        for address in list_addresses(self._open_itdb().contents.tracks):
            track = cast(address, POINTER(Itdb_Track))
            tracks[track.contents.dbid] = track
        for track_id in track_ids:
            if track_id not in tracks:
                raise DatabaseError("A track to put in a playlist isn't in the iPod database")
            gpod.itdb_playlist_add_track(playlist, tracks[track_id], -1)

    def _find_playlist(self, playlist_id: int) -> Any:
        """Return a pointer to the only playlist with this ID, or raise `DatabaseError`."""
        playlists = [
            cast(address, POINTER(Itdb_Playlist))
            for address in list_addresses(self._open_itdb().contents.playlists)
        ]
        matches = [playlist for playlist in playlists if playlist.contents.id == playlist_id]
        if not matches:
            raise DatabaseError("The playlist isn't in the iPod database")
        if len(matches) > 1:
            raise DatabaseError(f"The iPod database has {len(matches)} playlists with the same ID")
        return matches[0]

    def write(self) -> None:
        """Write the database back to where it was opened. Raises `DatabaseError` if that fails.

        This has no safety net of its own, so only use it on a copy. `edit_database()` does that.
        """
        libs = load_libraries()
        error = POINTER(GError)()
        if not libs.gpod.itdb_write(self._open_itdb(), byref(error)):
            message = "unknown error"
            if error:
                message = copy_text(error.contents.message)
                libs.glib.g_error_free(error)
            raise DatabaseError(f"Could not write the iPod database: {message}")

    def _open_itdb(self) -> Any:
        """Return the database pointer, or raise `DatabaseError` if it was already freed."""
        if not self._itdb:
            raise DatabaseError("The iPod database is closed")
        return self._itdb

    def _tracks_by_address(self) -> dict[int, Track]:
        """Key tracks by C address, because playlist members are pointers to tracks."""
        return {
            address: _copy_track(cast(address, POINTER(Itdb_Track)).contents)
            for address in list_addresses(self._open_itdb().contents.tracks)
        }


def _copy_track(track: Itdb_Track) -> Track:
    """Copy a C track into a `Track`."""
    return Track(
        title=copy_text(track.title),
        artist=copy_text(track.artist),
        album=copy_text(track.album),
        album_artist=copy_text(track.albumartist),
        genre=copy_text(track.genre),
        composer=copy_text(track.composer),
        comment=copy_text(track.comment),
        grouping=copy_text(track.grouping),
        sort_title=copy_text(track.sort_title),
        sort_artist=copy_text(track.sort_artist),
        sort_album=copy_text(track.sort_album),
        sort_album_artist=copy_text(track.sort_albumartist),
        sort_composer=copy_text(track.sort_composer),
        compilation=bool(track.compilation),
        year=track.year,
        track_number=track.track_nr,
        track_total=track.tracks,
        disc_number=track.cd_nr,
        disc_total=track.cds,
        ipod_path=copy_text(track.ipod_path),
        length_ms=track.tracklen,
        bitrate_kbps=track.bitrate,
        size_bytes=track.size,
        is_podcast=bool(track.mediatype & MEDIA_TYPE_PODCAST),
    )


def _set_field(track: Itdb_Track, name: str, value: str | int) -> None:
    """Set a field of a C track. Empty text is stored as no text, as libgpod does."""
    if not isinstance(value, str):
        setattr(track, name, value)
        return
    glib = load_libraries().glib
    glib.g_free(getattr(track, name))
    # libgpod frees its strings with g_free, so it needs its own copy.
    setattr(track, name, glib.g_strdup(value.encode()) if value else None)


def _c_field_values(new: NewTrack) -> dict[str, str | int]:
    """Return the values of the C track's fields. libgpod sets the others when it adds the track."""
    is_mp3 = new.ipod_path.endswith(".mp3")
    return {
        **{c_name: getattr(new, name) for name, c_name in TAG_FIELDS.items()},
        "ipod_path": new.ipod_path,
        "filetype": new.file_type,
        "tracklen": new.length_ms,
        "bitrate": new.bitrate_kbps,
        "size": new.size_bytes,
        "samplerate": new.sample_rate,
        "time_added": int(time.time()),
        # One file with a wrong date shouldn't stop the others.
        "time_modified": new.modified if 0 <= new.modified <= LATEST_DATE else 0,
        "filetype_marker": int.from_bytes(b"MP3 " if is_mp3 else b"M4A ", "big"),
        "type1": new.is_variable_bitrate,
        "type2": is_mp3,
        "mediatype": MEDIA_TYPE_AUDIO,
        "has_artwork": NO_ARTWORK,
    }
