from dataclasses import replace
from pathlib import Path

import pytest
from conftest import add_tracks
from helpers import ITUNES, snapshot

from gonk.gpod import (
    Database,
    DatabaseError,
    LibgpodNotFoundError,
    Playlist,
    TrackChanges,
    has_other_changes,
)

ITUNESDB = f"{ITUNES}/iTunesDB"

DETAILS = ("ipod_path", "length_ms", "bitrate_kbps", "size_bytes", "is_podcast")

FULL_TRACK = {
    "title": "Jóga",
    "artist": "Björk",
    "album": "Homogenic",
    "albumartist": "Björk Guðmundsdóttir",
    "genre": "Electronic",
    "composer": "Sjón",
    "comment": "日本盤",
    "grouping": "Singles",
    "sort_title": "Joga",
    "sort_artist": "Bjork",
    "sort_album": "Homogenic, sorted",
    "sort_albumartist": "Bjork Gudmundsdottir",
    "sort_composer": "Sjon",
    "compilation": 1,
    "year": 1997,
    "track_nr": 2,
    "tracks": 10,
    "cd_nr": 1,
    "cds": 3,
    "ipod_path": ":iPod_Control:Music:F00:joga.mp3",
    "tracklen": 305000,
    "bitrate": 320,
    "size": 12_200_000,
}


def test_empty_ipod(fake_ipod: Path) -> None:
    """A new iPod has a name and a master playlist, but no tracks."""
    with Database.open(fake_ipod) as db:
        assert db.name == "TEST"
        assert db.tracks() == []
        [library] = db.playlists()
    assert library == Playlist(
        playlist_id=library.playlist_id,
        name="TEST",
        is_master=True,
        is_smart=False,
        is_podcast=False,
        track_ids=(),
    )


def test_reads_every_track_field(fake_ipod: Path) -> None:
    """Every `Track` field comes from the matching C field, including non-ASCII text."""
    add_tracks(fake_ipod, [FULL_TRACK], "Favourites")
    with Database.open(fake_ipod) as db:
        [track] = db.tracks()

    assert track.title == "Jóga"
    assert track.artist == "Björk"
    assert track.album == "Homogenic"
    assert track.album_artist == "Björk Guðmundsdóttir"
    assert track.genre == "Electronic"
    assert track.composer == "Sjón"
    assert track.comment == "日本盤"
    assert track.grouping == "Singles"
    assert track.sort_title == "Joga"
    assert track.sort_artist == "Bjork"
    assert track.sort_album == "Homogenic, sorted"
    assert track.sort_album_artist == "Bjork Gudmundsdottir"
    assert track.sort_composer == "Sjon"
    assert track.compilation is True
    assert track.year == 1997
    assert (track.track_number, track.track_total) == (2, 10)
    assert (track.disc_number, track.disc_total) == (1, 3)
    assert track.ipod_path == ":iPod_Control:Music:F00:joga.mp3"
    assert track.length_ms == 305000
    assert track.bitrate_kbps == 320
    assert track.size_bytes == 12_200_000


def test_unset_fields_are_empty(fake_ipod: Path) -> None:
    """Fields the database leaves unset read as empty text, 0 or False."""
    add_tracks(fake_ipod, [{"title": "Untagged"}], "Favourites")
    with Database.open(fake_ipod) as db:
        [track] = db.tracks()
    assert track.artist == ""
    assert track.sort_artist == ""
    assert track.year == 0
    assert track.compilation is False


def test_playlists_keep_track_order_after_close(fake_ipod: Path) -> None:
    """Playlists keep their order and stay readable after the database is freed."""
    add_tracks(fake_ipod, [{"title": "One"}, {"title": "Two"}], "Favourites")
    with Database.open(fake_ipod) as db:
        master, favourites = db.playlists()
        titles = {track_id: track.title for track_id, track in db.tracks_by_id().items()}

    assert master.is_master
    assert favourites.name == "Favourites"
    assert not favourites.is_master
    assert [titles[track_id] for track_id in favourites.track_ids] == ["One", "Two"]


def test_missing_database(tmp_path: Path) -> None:
    """A folder without an iPod database is reported as such."""
    with pytest.raises(DatabaseError, match="Couldn't find an iPod database"):
        Database.open(tmp_path)


def test_truncated_database_reports_libgpod_message(fake_ipod: Path) -> None:
    """A database that is cut short raises an error with libgpod's own message."""
    itunesdb = fake_ipod / ITUNESDB
    itunesdb.write_bytes(itunesdb.read_bytes()[:100])
    with pytest.raises(DatabaseError, match="Illegal seek"):
        Database.open(fake_ipod)


def test_partly_read_database_is_rejected(fake_ipod: Path) -> None:
    """libgpod returns a database as well as an error when the damage is inside a playlist."""
    add_tracks(fake_ipod, [{"title": "One"}, {"title": "Two"}], "Favourites")
    itunesdb = fake_ipod / ITUNESDB
    # "mhip" marks a playlist entry. Without its marker, the playlist's entry count is wrong.
    itunesdb.write_bytes(itunesdb.read_bytes().replace(b"mhip", b"xxxx", 1))
    with pytest.raises(DatabaseError, match="is corrupt"):
        Database.open(fake_ipod)


def test_file_that_is_not_a_database(fake_ipod: Path) -> None:
    """gonk supplies its own message, because libgpod gives none for this case."""
    (fake_ipod / ITUNESDB).write_bytes(b"not a database")
    with pytest.raises(DatabaseError, match="not a valid iTunesDB"):
        Database.open(fake_ipod)


def test_close_twice_then_read(fake_ipod: Path) -> None:
    """Closing twice is safe, and reading afterwards raises instead of using freed memory."""
    db = Database.open(fake_ipod)
    db.close()
    db.close()
    with pytest.raises(DatabaseError, match="closed"):
        db.tracks()
    with pytest.raises(DatabaseError, match="closed"):
        db.playlists()
    with pytest.raises(DatabaseError, match="closed"):
        _ = db.name


@pytest.mark.usefixtures("no_libgpod")
def test_missing_library_names_the_package(tmp_path: Path) -> None:
    """The error says which package to install."""
    with pytest.raises(LibgpodNotFoundError, match="libgpod4t64"):
        Database.open(tmp_path)


def test_change_tags(fake_ipod: Path) -> None:
    """Every tag can be set or cleared, also on a track without any, and all other details stay."""
    add_tracks(fake_ipod, [{**FULL_TRACK, "rating": 80, "playcount": 5}, {}], "Favourites")
    before = snapshot(fake_ipod)
    with Database.open(fake_ipod) as db:
        [(full_id, full), (empty_id, empty)] = db.tracks_by_id().items()
        # Only the tags should be used.
        swapped = {full_id: replace(empty, length_ms=1), empty_id: replace(full, length_ms=1)}
        db.change_tags(swapped)
        db.write()
    with Database.open(fake_ipod) as db:
        tracks = db.tracks_by_id()
    details = {name: getattr(full, name) for name in DETAILS}
    assert tracks[full_id] == replace(empty, **details)
    details = {name: getattr(empty, name) for name in DETAILS}
    assert tracks[empty_id] == replace(full, **details)
    after = snapshot(fake_ipod)
    assert (after.tracks[full_id]["rating"], after.tracks[full_id]["playcount"]) == (80, 5)
    assert not has_other_changes(before, after, TrackChanges(edited=frozenset(swapped)))


def test_change_tags_of_a_missing_track(fake_ipod: Path) -> None:
    """A track that isn't there is an error, not something to skip."""
    add_tracks(fake_ipod, [FULL_TRACK], "Favourites")
    with Database.open(fake_ipod) as db:
        [track] = db.tracks()
        with pytest.raises(DatabaseError, match="isn't in the iPod database"):
            db.change_tags({1: track})
