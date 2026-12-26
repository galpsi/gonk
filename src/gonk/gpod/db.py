"""Read and write an iPod's database through libgpod.

Everything returned to callers is a copy, so it stays valid after the database is closed.
"""

import os
from ctypes import POINTER, byref, cast
from dataclasses import dataclass
from types import TracebackType
from typing import Any, Self

from gonk.gpod._lib import load
from gonk.gpod.errors import DatabaseError
from gonk.gpod.snapshot import Snapshot, take_snapshot
from gonk.gpod.structs import GError, Itdb_Playlist, Itdb_Track
from gonk.gpod.values import addresses, text

MASTER_PLAYLIST_TYPE = 1  # ITDB_PL_TYPE_MPL in itdb.h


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


@dataclass(frozen=True)
class Playlist:
    """A copy of one playlist. The master playlist holds the whole library."""

    name: str
    is_master: bool
    is_smart: bool
    tracks: tuple[Track, ...]


class Database:
    """An open iPod database. Use `Database.open()` in a `with` block."""

    def __init__(self, itdb: Any) -> None:
        """Take ownership of a parsed `Itdb_iTunesDB` pointer, which `close()` frees."""
        self._itdb = itdb

    @classmethod
    def open(cls, mountpoint: str | os.PathLike[str]) -> Self:
        """Open the database of the iPod mounted at `mountpoint`.

        Raises `DatabaseError` if it is missing, invalid, or only partly readable.
        """
        libs = load()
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
            message = text(error.contents.message)
            libs.glib.g_error_free(error)
        raise DatabaseError(f"Could not read the iPod database at {mountpoint}: {message}")

    def close(self) -> None:
        """Free the database. Closing it again does nothing."""
        if self._itdb:
            load().gpod.itdb_free(self._itdb)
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
        master = load().gpod.itdb_playlist_mpl(self._open_itdb())
        return text(master.contents.name) if master else ""

    def tracks(self) -> list[Track]:
        """Return every track on the iPod, in database order."""
        return list(self._tracks_by_address().values())

    def playlists(self) -> list[Playlist]:
        """Return every playlist with its tracks, including the master playlist."""
        tracks = self._tracks_by_address()
        playlists = []
        for address in addresses(self._open_itdb().contents.playlists):
            playlist = cast(address, POINTER(Itdb_Playlist)).contents
            playlists.append(
                Playlist(
                    name=text(playlist.name),
                    is_master=playlist.type == MASTER_PLAYLIST_TYPE,
                    is_smart=bool(playlist.is_spl),
                    tracks=tuple(tracks[member] for member in addresses(playlist.members)),
                )
            )
        return playlists

    @property
    def generation(self) -> int:
        """The kind of iPod, as an `Itdb_IpodGeneration` from itdb.h, or 0 if it is unknown."""
        info = load().gpod.itdb_device_get_ipod_info(self._open_itdb().contents.device)
        return int(info.contents.ipod_generation) if info else 0

    def snapshot(self) -> Snapshot:
        """Copy everything a write has to keep, to compare it with later.

        Raises `DatabaseError` if tracks can't be told apart by their `dbid`, or if a playlist has
        a track that isn't in the database.
        """
        return take_snapshot(self._open_itdb().contents)

    def write(self) -> None:
        """Write the database back to where it was opened. Raises `DatabaseError` if that fails.

        This has no safety net of its own, so only use it on a copy. `edit()` does that.
        """
        libs = load()
        error = POINTER(GError)()
        if not libs.gpod.itdb_write(self._open_itdb(), byref(error)):
            message = "unknown error"
            if error:
                message = text(error.contents.message)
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
            address: _track(cast(address, POINTER(Itdb_Track)).contents)
            for address in addresses(self._open_itdb().contents.tracks)
        }


def _track(track: Itdb_Track) -> Track:
    """Copy a C track into a `Track`."""
    return Track(
        title=text(track.title),
        artist=text(track.artist),
        album=text(track.album),
        album_artist=text(track.albumartist),
        genre=text(track.genre),
        composer=text(track.composer),
        comment=text(track.comment),
        grouping=text(track.grouping),
        sort_title=text(track.sort_title),
        sort_artist=text(track.sort_artist),
        sort_album=text(track.sort_album),
        sort_composer=text(track.sort_composer),
        compilation=bool(track.compilation),
        year=track.year,
        track_number=track.track_nr,
        track_total=track.tracks,
        disc_number=track.cd_nr,
        disc_total=track.cds,
        ipod_path=text(track.ipod_path),
        length_ms=track.tracklen,
        bitrate_kbps=track.bitrate,
        size_bytes=track.size,
    )
