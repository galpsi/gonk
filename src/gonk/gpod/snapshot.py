"""Copy everything in an iPod's database that a write has to keep."""

from ctypes import POINTER, Structure, byref, c_void_p, cast
from dataclasses import dataclass
from typing import Any

from gonk.gpod._lib import load_libraries
from gonk.gpod.errors import DatabaseError
from gonk.gpod.structs import (
    Itdb_Chapter,
    Itdb_Chapterdata,
    Itdb_iTunesDB,
    Itdb_Playlist,
    Itdb_SPLRule,
    Itdb_Track,
)
from gonk.gpod.values import copy_text, list_addresses

# Fields that aren't in the file, or that libgpod gives a new value on every write. All others
# are compared, so that a field nobody thought of can't get lost unnoticed.
NOT_KEPT = {
    "itdb",
    "id",
    "num",
    "priv",
    "recent_playcount",  # already added to playcount
    "recent_skipcount",
    "transferred",
    "usertype",
    "userdata",
    "userdata_duplicate",
    "userdata_destroy",
}

YES_OR_NO_RULE = 8  # ITDB_SPLAT_NONE in itdb.h

Record = dict[str, Any]


@dataclass(frozen=True)
class TrackChanges:
    """The `dbid`s of the tracks that a change added, edited and removed."""

    added: frozenset[int] = frozenset()
    edited: frozenset[int] = frozenset()
    removed: frozenset[int] = frozenset()


@dataclass(frozen=True)
class Snapshot:
    """A database's tracks by `dbid`, and its playlists in order, with tracks as `dbid`s."""

    tracks: dict[int, Record]
    playlists: list[Record]

    def without(self, track_ids: frozenset[int]) -> "Snapshot":
        """Leave out some tracks, also from the playlists."""
        return Snapshot(
            {
                track_id: track
                for track_id, track in self.tracks.items()
                if track_id not in track_ids
            },
            [
                {
                    **playlist,
                    "members": [
                        track_id for track_id in playlist["members"] if track_id not in track_ids
                    ],
                }
                for playlist in self.playlists
            ],
        )


def has_other_changes(before: Snapshot, after: Snapshot, changes: TrackChanges) -> bool:
    """Return whether anything differs apart from what `changes` says.

    Playlists may only gain or lose tracks that were added to the database or removed from it.
    """
    added_or_removed = changes.added | changes.removed
    all_changed = added_or_removed | changes.edited
    return (
        after.tracks.keys() - before.tracks.keys() != changes.added
        or before.tracks.keys() - after.tracks.keys() != changes.removed
        or before.without(all_changed).tracks != after.without(all_changed).tracks
        or before.without(added_or_removed).playlists != after.without(added_or_removed).playlists
    )


def take_snapshot(itdb: Itdb_iTunesDB) -> Snapshot:
    """Copy the tracks and playlists of an open database.

    Raises `DatabaseError` if two tracks have the same `dbid`, or if a playlist has a track that
    isn't in the database.
    """
    by_address = {
        address: _copy_track(cast(address, POINTER(Itdb_Track)).contents)
        for address in list_addresses(itdb.tracks)
    }
    tracks = {track["dbid"]: track for track in by_address.values()}
    if len(tracks) != len(by_address):
        raise DatabaseError("Two tracks in the iPod database have the same ID")
    return Snapshot(
        tracks=tracks,
        playlists=[
            _copy_playlist(cast(address, POINTER(Itdb_Playlist)).contents, by_address)
            for address in list_addresses(itdb.playlists)
        ],
    )


def _copy_fields(struct: Structure, skip: set[str]) -> Record:
    """Copy the numbers and strings of a C structure."""
    values: Record = {}
    for name, kind, *_ in struct._fields_:
        if name in skip or name in NOT_KEPT or name.startswith("reserved"):
            continue
        value = getattr(struct, name)
        values[name] = copy_text(value) if kind is c_void_p else value
    return values


def _copy_track(track: Itdb_Track) -> Record:
    """Copy a track and its chapters."""
    fields = _copy_fields(track, {"chapterdata", "artwork"})
    fields["checked"] = bool(track.checked)  # libgpod writes any other number as 1
    fields["chapterdata"] = {}
    fields["chapters"] = []
    if track.chapterdata:
        data = cast(track.chapterdata, POINTER(Itdb_Chapterdata)).contents
        fields["chapterdata"] = _copy_fields(data, {"chapters"})
        for address in list_addresses(data.chapters):
            chapter = cast(address, POINTER(Itdb_Chapter)).contents
            fields["chapters"].append(_copy_fields(chapter, set()))
    return fields


def _copy_playlist(playlist: Itdb_Playlist, tracks: dict[int, Record]) -> Record:
    """Copy a playlist, its tracks and its smart playlist rules."""
    fields = _copy_fields(playlist, {"members", "splpref", "splrules"})
    fields["id"] = playlist.id
    members = list(list_addresses(playlist.members))
    if not tracks.keys() >= set(members):
        raise DatabaseError("A playlist has a track that isn't in the iPod database")
    fields["members"] = [tracks[address]["dbid"] for address in members]
    if playlist.podcastflag:
        # libgpod groups podcasts by show, so their order isn't kept.
        fields["members"].sort()
    fields["preferences"] = _copy_fields(playlist.splpref, set())
    fields["preferences"]["checkrules"] = bool(playlist.splpref.checkrules)
    fields["splrules"] = _copy_fields(playlist.splrules, {"rules"})
    fields["rules"] = [
        _copy_rule(cast(address, POINTER(Itdb_SPLRule)).contents)
        for address in list_addresses(playlist.splrules.rules)
    ]
    return fields


def _copy_rule(rule: Itdb_SPLRule) -> Record:
    """Copy a smart playlist rule, with the values it doesn't use as libgpod writes them.

    For yes-or-no rules, libgpod also clears the main value. That may matter, so it still counts
    as a difference.
    """
    copy = Itdb_SPLRule.from_buffer_copy(rule)
    gpod = load_libraries().gpod
    if gpod.itdb_splr_get_action_type(byref(copy)) != YES_OR_NO_RULE:
        gpod.itdb_splr_validate(byref(copy))
    return _copy_fields(copy, set())
