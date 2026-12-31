import errno
import os
import shutil
from ctypes import POINTER, c_char_p, c_uint32, c_void_p, cast
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from conftest import add_tracks, writing_functions
from helpers import ITUNES, files_in, playlist_file, snapshot

from gonk import backup
from gonk.device import read_ipod_ids
from gonk.edit import EditError, edit_database
from gonk.gpod import Database, DatabaseError, PlaylistAddition, TrackChanges
from gonk.gpod.raw import find_lost_text
from gonk.gpod.structs import (
    Itdb_Chapterdata,
    Itdb_iTunesDB,
    Itdb_Playlist,
    Itdb_SPLRule,
    Itdb_Track,
)
from gonk.gpod.values import copy_text, list_addresses
from gonk.ipod_files import IpodFileError, read_database_files

NO_CHANGES = TrackChanges()
PODCAST = {"title": "Episode", "podcasturl": "https://example.com/1.mp3", "mediatype": 4}


def tracks_in(db: Database) -> list[Itdb_Track]:
    """Return the C tracks of an open database."""
    pointers = list_addresses(db._open_itdb().contents.tracks)
    return [cast(address, POINTER(Itdb_Track)).contents for address in pointers]


def playlists_in(db: Database) -> list[Itdb_Playlist]:
    """Return the C playlists of an open database."""
    pointers = list_addresses(db._open_itdb().contents.playlists)
    return [cast(address, POINTER(Itdb_Playlist)).contents for address in pointers]


def change_nothing(db: Database) -> TrackChanges:
    """Leave the database as it is."""
    return NO_CHANGES


def rename_first(db: Database) -> TrackChanges:
    """Give the first track another title, and say so."""
    _, glib = writing_functions()
    track = tracks_in(db)[0]
    glib.g_free(track.title)
    track.title = glib.g_strdup(b"Renamed")
    return TrackChanges(edited=frozenset({track.dbid}))


def play_counts(plays: list[int]) -> bytes:
    """Write the file in which an iPod records plays, with one entry for each track."""
    entries = b"".join(count.to_bytes(4, "little") + bytes(12) for count in plays)
    numbers = b"".join(number.to_bytes(4, "little") for number in (96, 16, len(plays)))
    return (b"mhdp" + numbers).ljust(96, b"\0") + entries


@pytest.fixture
def library(fake_ipod: Path) -> Path:
    """An iPod with chapters, a rating, a podcast outside the library, and a smart playlist."""
    songs = [
        {"title": "One", "artist": "Björk", "rating": 80, "playcount": 5, "bookmark_time": 1234},
        {"title": "Book", "mediatype": 8, "remember_playback_position": 1},
    ]
    add_tracks(fake_ipod, songs, "Favourites")
    gpod, glib = writing_functions()
    gpod.itdb_chapterdata_new.restype = c_void_p
    gpod.itdb_chapterdata_add_chapter.argtypes = [c_void_p, c_uint32, c_char_p]
    gpod.itdb_playlist_podcasts.argtypes = [POINTER(Itdb_iTunesDB)]
    gpod.itdb_playlist_podcasts.restype = POINTER(Itdb_Playlist)
    gpod.itdb_playlist_set_podcasts.argtypes = [POINTER(Itdb_Playlist)]
    gpod.itdb_playlist_set_podcasts.restype = None
    with Database.open(fake_ipod) as db:
        itdb = db._open_itdb()
        book = tracks_in(db)[1]
        if not book.chapterdata:
            book.chapterdata = gpod.itdb_chapterdata_new()
        gpod.itdb_chapterdata_add_chapter(book.chapterdata, 1, b"Chapter 1")
        gpod.itdb_chapterdata_add_chapter(book.chapterdata, 60_000, b"Chapter 2")

        podcasts = gpod.itdb_playlist_new(b"Podcasts", False)
        gpod.itdb_playlist_add(itdb, podcasts, -1)
        gpod.itdb_playlist_set_podcasts(podcasts)
        for number in (2, 1):
            episode = gpod.itdb_track_new()
            for name, value in PODCAST.items():
                owned = glib.g_strdup(value.encode()) if isinstance(value, str) else value
                setattr(episode.contents, name, owned)
            episode.contents.album = glib.g_strdup(b"Show %d" % number)
            gpod.itdb_track_add(itdb, episode, -1)
            # libgpod sorts by show, so these IDs end up out of order.
            episode.contents.dbid = 3 - number
            gpod.itdb_playlist_add_track(podcasts, episode, -1)

        smart = gpod.itdb_playlist_new(b"Smart", True)
        gpod.itdb_playlist_add(itdb, smart, -1)
        rule = cast(
            next(list_addresses(smart.contents.splrules.rules)), POINTER(Itdb_SPLRule)
        ).contents
        rule.string = glib.g_strdup(b"Bj\xc3\xb6rk")
        db.write()
    return fake_ipod


def test_the_library_fixture_has_everything(library: Path) -> None:
    """The other tests only mean something if the snapshot sees all of these."""
    found = snapshot(library)
    one, book, *podcasts = found.tracks.values()
    assert (one["title"], one["rating"], one["playcount"]) == ("One", 80, 5)
    assert one["bookmark_time"] == 1234
    chapters = [(chapter["startpos"], chapter["chaptertitle"]) for chapter in book["chapters"]]
    assert chapters == [(1, "Chapter 1"), (60_000, "Chapter 2")]
    assert [episode["podcasturl"] for episode in podcasts] == [PODCAST["podcasturl"]] * 2
    master, favourites, podcast_list, smart = found.playlists
    assert master["members"] == favourites["members"] == [one["dbid"], book["dbid"]]
    assert podcast_list["podcastflag"] == 1
    assert podcast_list["members"] == sorted(episode["dbid"] for episode in podcasts)
    assert [rule["string"] for rule in smart["rules"]] == ["Björk"]


def test_changing_nothing_keeps_everything(library: Path) -> None:
    """Tracks, chapters, podcasts, playlists and smart playlist rules all survive a write."""
    before = snapshot(library)
    edit_database(library, change_nothing)
    assert snapshot(library) == before


def test_change_is_made_and_backed_up(library: Path) -> None:
    """Only the changed track is different, and the old database can be restored."""
    old, before = read_database_files(library), snapshot(library)
    saved = edit_database(library, rename_first)
    after = snapshot(library)
    first, *others = before.tracks
    assert after.tracks[first] == {**before.tracks[first], "title": "Renamed"}
    assert after.without(frozenset({first})) == before.without(frozenset({first}))
    assert others
    assert saved
    assert saved.is_automatic
    assert backup.load_backup_files(saved) == old


def test_old_backups_are_deleted_after_a_change(
    library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A dry run or a change that fails deletes nothing."""
    monkeypatch.setattr(backup, "NEWEST_BACKUPS_KEPT", 1)
    with (library / "iPod_Control/Device/SysInfo").open("a") as sysinfo:
        sysinfo.write("\nFirewireGuid: 0x000A27\n")
    ipod_ids = read_ipod_ids(library)
    state = read_database_files(library)
    first, *_ = [backup.save_backup(ipod_ids, state, is_automatic=True) for _ in range(3)]
    edit_database(library, rename_first, dry_run=True)
    with pytest.raises(EditError):
        edit_database(library, lose_track)
    assert len(backup.list_backups(ipod_ids)) == 3
    newest = edit_database(library, rename_first)
    assert backup.list_backups(ipod_ids) == [newest, first]


def test_dry_run_only_reads(library: Path, data_home: Path) -> None:
    """The change is made and checked, but neither the iPod nor the backups change."""
    calls = []

    def change(db: Database) -> TrackChanges:
        """Note that the change was tried."""
        calls.append(db)
        return rename_first(db)

    before = files_in(library)
    assert edit_database(library, change, dry_run=True) is None
    assert files_in(library) == before
    assert not data_home.exists()
    assert calls


def test_dry_run_reports_a_bad_change(library: Path) -> None:
    """A dry run finds the same problems as a real one."""
    with pytest.raises(EditError, match="other tracks"):
        edit_database(library, change_rating, dry_run=True)


def test_new_plays_are_added_once(library: Path) -> None:
    """The iPod's own record of plays goes into the database, and is then removed."""
    plays = library / ITUNES / "Play Counts"
    plays.write_bytes(play_counts([2, 1, 0, 0]))
    saved = edit_database(library, change_nothing)
    assert [track["playcount"] for track in snapshot(library).tracks.values()] == [7, 1, 0, 0]
    assert set(read_database_files(library)) == {"iTunesDB"}
    assert saved
    assert (saved.folder / "Play Counts").read_bytes() == play_counts([2, 1, 0, 0])


def test_on_the_go_playlists_become_normal_ones(library: Path) -> None:
    """Playlists made on the iPod aren't lost, and aren't added a second time."""
    data = playlist_file(1)
    (library / ITUNES / "OTGPlaylistInfo").write_bytes(data)
    (library / ITUNES / "OTGPlaylistInfo_1").write_bytes(data)
    edit_database(library, change_nothing)
    after = snapshot(library)
    edit_database(library, change_nothing)
    assert snapshot(library) == after
    assert set(read_database_files(library)) == {"iTunesDB"}
    second = list(after.tracks)[1]
    assert [playlist["members"] for playlist in after.playlists[-2:]] == [[second], [second]]


def test_leftover_on_the_go_files(library: Path) -> None:
    """libgpod only deletes the first file, so the others are playlists it already added."""
    before = snapshot(library)
    (library / ITUNES / "OTGPlaylistInfo_1").write_bytes(b"leftover")
    saved = edit_database(library, change_nothing)
    assert snapshot(library) == before
    assert saved
    assert (saved.folder / "OTGPlaylistInfo_1").read_bytes() == b"leftover"


def test_adding_a_track(library: Path) -> None:
    """A new track can go in the library and in a playlist, and everything else is kept."""
    gpod, glib = writing_functions()

    def add(db: Database) -> TrackChanges:
        """Add a track to the library and to Favourites."""
        track = gpod.itdb_track_new()
        track.contents.title = glib.g_strdup(b"New")
        gpod.itdb_track_add(db._open_itdb(), track, -1)
        for playlist in playlists_in(db)[:2]:
            gpod.itdb_playlist_add_track(playlist, track, -1)
        return TrackChanges(added=frozenset({track.contents.dbid}))

    before = snapshot(library)
    edit_database(library, add)
    after = snapshot(library)
    [new] = after.tracks.keys() - before.tracks.keys()
    assert after.tracks[new]["title"] == "New"
    assert [new in playlist["members"] for playlist in after.playlists] == [
        True,
        True,
        False,
        False,
    ]
    assert after.without(frozenset({new})) == before


def lose_track(db: Database) -> TrackChanges:
    """Take a track out of the library without saying so."""
    gpod, _ = writing_functions()
    track = tracks_in(db)[0]
    for playlist in playlists_in(db):
        gpod.itdb_playlist_remove_track(playlist, track)
    gpod.itdb_track_remove(track)
    return NO_CHANGES


def change_rating(db: Database) -> TrackChanges:
    """Change a detail of a track without saying so."""
    tracks_in(db)[0].rating = 20
    return NO_CHANGES


def change_podcast(db: Database) -> TrackChanges:
    """Change a podcast while saying that another track was changed."""
    first, *_, podcast = tracks_in(db)
    podcast.mediatype = 1
    return TrackChanges(edited=frozenset({first.dbid}))


def change_rule(db: Database) -> TrackChanges:
    """Change what a smart playlist looks for."""
    playlists_in(db)[-1].splrules.match_operator ^= 1
    return NO_CHANGES


def lose_chapter(db: Database) -> TrackChanges:
    """Forget the chapters of an audiobook."""
    book = tracks_in(db)[1]
    cast(book.chapterdata, POINTER(Itdb_Chapterdata)).contents.chapters = None
    return NO_CHANGES


def test_removing_a_track(library: Path) -> None:
    """A track that is meant to go also leaves its playlists, and everything else is kept."""

    def remove(db: Database) -> TrackChanges:
        """Remove the first track, and say so."""
        track_id = tracks_in(db)[0].dbid
        lose_track(db)
        return TrackChanges(removed=frozenset({track_id}))

    before = snapshot(library)
    edit_database(library, remove)
    after = snapshot(library)
    assert len(after.tracks) == len(before.tracks) - 1
    assert after == before.without(frozenset(list(before.tracks)[:1]))


def change_unknown_rule_value(db: Database) -> TrackChanges:
    """Change a value of a smart playlist that nobody knows the meaning of."""
    playlists_in(db)[-1].splrules.unk004 = 7
    return NO_CHANGES


def change_unknown_chapter_value(db: Database) -> TrackChanges:
    """Change a value of the chapters that nobody knows the meaning of."""
    book = tracks_in(db)[1]
    cast(book.chapterdata, POINTER(Itdb_Chapterdata)).contents.unk024 = 7
    return NO_CHANGES


def change_title(db: Database) -> TrackChanges:
    """Change a tag without saying so."""
    rename_first(db)
    return NO_CHANGES


def change_rating_and_title(db: Database) -> TrackChanges:
    """Change a song's rating along with its tags."""
    tracks_in(db)[0].rating = 20
    return rename_first(db)


def lose_playlist_entry(db: Database) -> TrackChanges:
    """Change a track, but also drop it from Favourites."""
    gpod, _ = writing_functions()
    gpod.itdb_playlist_remove_track(playlists_in(db)[1], tracks_in(db)[0])
    return rename_first(db)


def lose_edited_track(db: Database) -> TrackChanges:
    """Remove a track that was only meant to be edited."""
    track_id = tracks_in(db)[0].dbid
    lose_track(db)
    return TrackChanges(edited=frozenset({track_id}))


def keep_removed_track(db: Database) -> TrackChanges:
    """Say that a track was removed, but only take it out of its playlists."""
    gpod, _ = writing_functions()
    track = tracks_in(db)[0]
    gpod.itdb_playlist_remove_track(playlists_in(db)[1], track)
    return TrackChanges(removed=frozenset({track.dbid}))


def edit_instead_of_adding(db: Database) -> TrackChanges:
    """Change a track while saying that it is a new one."""
    return TrackChanges(added=rename_first(db).edited)


def test_adding_to_a_playlist(library: Path) -> None:
    """The tracks go at the end, in the order given. The other playlists stay the same."""

    def change(db: Database) -> TrackChanges:
        """Add both songs to Favourites again, the last one first."""
        return add_to_favourites(db, [track.dbid for track in tracks_in(db)[1::-1]])

    before = snapshot(library)
    one, book = list(before.tracks)[:2]
    edit_database(library, change)
    after = snapshot(library)
    assert after.playlists[1]["members"] == [one, book, book, one]
    assert after.playlists[1] | {"members": [one, book]} == before.playlists[1]
    assert after.tracks == before.tracks
    assert [*after.playlists[:1], *after.playlists[2:]] == [
        *before.playlists[:1],
        *before.playlists[2:],
    ]


def test_new_playlist(library: Path) -> None:
    """It comes after the others, which stay the same, even if one has the same tracks."""
    before = snapshot(library)
    favourites = before.playlists[1]["members"]
    edit_database(library, lambda db: create_road_trip(db, favourites))
    after = snapshot(library)
    assert after.tracks == before.tracks
    assert after.playlists[:-1] == before.playlists
    new = after.playlists[-1]
    assert (new["name"], new["members"], new["is_spl"]) == ("Road trip", favourites, 0)


def add_to_favourites(db: Database, track_ids: list[int]) -> TrackChanges:
    """Add tracks to Favourites, and say so."""
    playlist_id = db.playlists()[1].playlist_id
    db.add_to_playlist(playlist_id, track_ids)
    addition = PlaylistAddition(playlist_id, tuple(track_ids))
    return TrackChanges(added_to_playlist=addition)


def create_road_trip(db: Database, track_ids: list[int]) -> TrackChanges:
    """Create a playlist with some tracks, and say so."""
    playlist_id = db.create_playlist("Road trip")
    db.add_to_playlist(playlist_id, track_ids)
    addition = PlaylistAddition(playlist_id, tuple(track_ids))
    return TrackChanges(added_to_playlist=addition)


def add_to_playlist_unannounced(db: Database) -> TrackChanges:
    """Add a track to a playlist without saying so."""
    add_to_favourites(db, [tracks_in(db)[0].dbid])
    return NO_CHANGES


def create_playlist_unannounced(db: Database) -> TrackChanges:
    """Create a playlist without saying so."""
    db.create_playlist("Road trip")
    return NO_CHANGES


def add_to_two_playlists(db: Database) -> TrackChanges:
    """Add a track to two playlists, but only mention one."""
    track_id = tracks_in(db)[0].dbid
    db.add_to_playlist(db.playlists()[-1].playlist_id, [track_id])
    return add_to_favourites(db, [track_id])


def add_another_track(db: Database) -> TrackChanges:
    """Add another track to a playlist than the one that is mentioned."""
    one, book = (track.dbid for track in tracks_in(db)[:2])
    changes = add_to_favourites(db, [one])
    assert changes.added_to_playlist
    return TrackChanges(added_to_playlist=replace(changes.added_to_playlist, track_ids=(book,)))


def reorder_playlist(db: Database) -> TrackChanges:
    """Move the first track of a playlist, along with adding one."""
    gpod, _ = writing_functions()
    one = tracks_in(db)[0]
    favourites = playlists_in(db)[1]
    gpod.itdb_playlist_remove_track(favourites, one)
    gpod.itdb_playlist_add_track(favourites, one, -1)
    return add_to_favourites(db, [one.dbid])


def rename_playlist(db: Database) -> TrackChanges:
    """Rename a playlist, along with adding a track to it."""
    _, glib = writing_functions()
    favourites = playlists_in(db)[1]
    glib.g_free(favourites.name)
    favourites.name = glib.g_strdup(b"Renamed")
    return add_to_favourites(db, [tracks_in(db)[0].dbid])


def add_to_new_playlist_twice(db: Database) -> TrackChanges:
    """Create a playlist with one more track than is mentioned."""
    track_id = tracks_in(db)[0].dbid
    changes = create_road_trip(db, [track_id])
    assert changes.added_to_playlist
    db.add_to_playlist(changes.added_to_playlist.playlist_id, [track_id])
    return changes


@pytest.mark.parametrize(
    "change",
    [
        lose_track,
        lose_edited_track,
        keep_removed_track,
        edit_instead_of_adding,
        change_rating,
        change_title,
        change_rating_and_title,
        change_podcast,
        change_rule,
        change_unknown_rule_value,
        lose_chapter,
        change_unknown_chapter_value,
        lose_playlist_entry,
        add_to_playlist_unannounced,
        create_playlist_unannounced,
        add_to_two_playlists,
        add_another_track,
        reorder_playlist,
        rename_playlist,
        add_to_new_playlist_twice,
    ],
)
def test_changes_to_anything_else_are_refused(library: Path, change: Any) -> None:
    """The iPod isn't written if something changed that wasn't meant to."""
    before = files_in(library)
    with pytest.raises(EditError, match="other tracks or playlists"):
        edit_database(library, change)
    assert files_in(library) == before


def test_a_change_that_is_not_written_correctly(library: Path) -> None:
    """The result has to be what the change made, also for the tracks it was meant to touch."""

    def too_large(db: Database) -> TrackChanges:
        """Set a rating that only fits in memory. The file keeps one byte, so it stays 0."""
        track = tracks_in(db)[1]
        track.rating = 256
        return TrackChanges(edited=frozenset({track.dbid}))

    before = files_in(library)
    with pytest.raises(EditError, match="intended changes"):
        edit_database(library, too_large)
    assert files_in(library) == before


def test_removed_track_left_in_a_playlist(library: Path) -> None:
    """The error is one that callers expect."""

    def change(db: Database) -> TrackChanges:
        """Remove a track without taking it out of its playlists."""
        gpod, _ = writing_functions()
        track = tracks_in(db)[0]
        track_id = track.dbid
        gpod.itdb_track_remove(track)
        return TrackChanges(removed=frozenset({track_id}))

    before = files_in(library)
    with pytest.raises(DatabaseError, match="playlist has a track"):
        edit_database(library, change)
    assert files_in(library) == before


def replace_in_database(mountpoint: Path, old: bytes, new: bytes) -> None:
    """Change every occurrence of some bytes in the database file."""
    assert len(old) == len(new)
    path = mountpoint / ITUNES / "iTunesDB"
    data = path.read_bytes()
    assert old in data
    path.write_bytes(data.replace(old, new))


BROKEN = "\ud800"  # the first half of a character that takes two


@pytest.mark.parametrize(
    ("encoding", "old", "new", "shown"),
    [
        ("utf-16-le", "One", f"{BROKEN}ne", "�ne"),
        ("utf-16-le", "One", f"O{BROKEN}e", "O�e"),
        ("utf-16-le", "One", "On\udc00", "On�"),
        ("utf-16-le", "Favourites", f"Fav{BROKEN}urites", "Fav�urites"),
        ("utf-16-be", "Björk", f"Bjö{BROKEN}k", "Bjö�k"),
        ("utf-16-be", "Björk", f"Björ{BROKEN}", "Björ�"),
        ("utf-16-be", "Chapter 2", f"Chapter {BROKEN}", "Chapter �"),
    ],
)
def test_damaged_text_is_not_lost(
    library: Path, encoding: str, old: str, new: str, shown: str
) -> None:
    """libgpod drops damaged titles, playlist names, rules and chapters when it opens a file."""
    replace_in_database(library, old.encode(encoding), new.encode(encoding, errors="surrogatepass"))
    before = files_in(library)
    with pytest.raises(EditError, match=f"such as {shown}$"):
        edit_database(library, change_nothing)
    assert files_in(library) == before


@pytest.mark.parametrize(
    ("new", "kept"), [(f"On{BROKEN}", "On"), (BROKEN * 3, ""), ("On\0", "On"), ("O😀", "O😀")]
)
def test_text_that_loses_nothing_readable(library: Path, new: str, kept: str) -> None:
    """A title that was cut off in the middle of its last character doesn't block the iPod."""
    replace_in_database(
        library, "One".encode("utf-16-le"), new.encode("utf-16-le", errors="surrogatepass")
    )
    edit_database(library, change_nothing)
    assert next(iter(snapshot(library).tracks.values()))["title"] == kept


def test_text_in_utf_8(library: Path) -> None:
    """Some databases have UTF-8 text, which libgpod drops if it is damaged."""
    path = library / ITUNES / "iTunesDB"
    text_type, title = (1).to_bytes(4, "little"), "One".encode("utf-16-le")
    start = path.read_bytes().index(title) - 16
    data = bytearray(path.read_bytes())
    assert data[start : start + 4] == text_type
    data[start : start + 4] = (2).to_bytes(4, "little")
    data[start + 16 : start + 22] = "Größ".encode()
    path.write_bytes(data)
    assert edit_database(library, change_nothing, dry_run=True) is None
    data[start + 18] = 0xFF
    path.write_bytes(data)
    with pytest.raises(EditError, match="such as Gr�"):
        edit_database(library, change_nothing)


@pytest.mark.parametrize("data", [b"mhbd", b"mhbd" + bytes(20), b"xxxx" + b"\x10" * 20])
def test_text_that_cannot_be_checked(data: bytes) -> None:
    """A file that is built in another way is refused, and can't make gonk hang."""
    with pytest.raises(DatabaseError, match="Could not check"):
        find_lost_text(data)


def smart_rule(db: Database) -> Itdb_SPLRule:
    """Return the C rule of the smart playlist."""
    rules = playlists_in(db)[-1].splrules.rules
    return cast(next(list_addresses(rules)), POINTER(Itdb_SPLRule)).contents


YEAR, DATE_ADDED, COMPILATION = 0x07, 0x10, 0x1F  # ITDB_SPLFIELD_* in itdb.h
IS, IS_IN_THE_LAST = 0x1, 0x200  # ITDB_SPLACTION_*


def write_rule(library: Path, field: int, action: int, value: int, units: int) -> None:
    """Replace the smart playlist's rule by one whose unused values are 0.

    libgpod can't write such a rule, so this changes the file.
    """
    with Database.open(library) as db:
        rule = smart_rule(db)
        rule.field, rule.action, rule.string = field, action, None
        rule.fromvalue, rule.fromdate, rule.fromunits = value, 3, units
        db.write()
    path = library / ITUNES / "iTunesDB"
    data = bytearray(path.read_bytes())
    start = 0
    while (start := data.find(b"SLst", start)) >= 0:
        values = [value, 3 if action == IS_IN_THE_LAST else 0, units, 0, 0, 0]
        first = start + 136 + 56
        data[first : first + 48] = b"".join(number.to_bytes(8, "big") for number in values)
        start = first
    path.write_bytes(data)


@pytest.mark.parametrize(
    ("field", "action", "value", "units"),
    [
        (YEAR, IS, 1999, 0),
        (YEAR, IS, 0xD800_0041_0041_0041, 0),  # would be damaged text if it weren't a number
        (DATE_ADDED, IS_IN_THE_LAST, 0, 86400),
    ],
)
def test_unused_rule_values(library: Path, field: int, action: int, value: int, units: int) -> None:
    """libgpod fills in values that a rule doesn't use, which doesn't change what it finds."""
    write_rule(library, field, action, value, units)
    edit_database(library, change_nothing)
    [rule] = snapshot(library).playlists[-1]["rules"]
    assert (rule["field"], rule["action"]) == (field, action)
    if action == IS:
        assert rule["fromvalue"] == value
    else:
        assert (rule["fromdate"], rule["fromunits"]) == (3, units)


def test_value_of_a_yes_or_no_rule(library: Path) -> None:
    """libgpod clears this value, but it may have a meaning."""
    write_rule(library, COMPILATION, IS, 1, 0)
    with pytest.raises(EditError, match="other tracks or playlists"):
        edit_database(library, change_nothing)


def test_flags_with_other_numbers(library: Path) -> None:
    """libgpod writes every number but 0 as 1, which means the same."""
    path = library / ITUNES / "iTunesDB"
    data = bytearray(path.read_bytes())
    data[data.index(b"mhit") + 120] = 2  # checked
    settings = data.index(b"SLst") - 96  # the block before the smart playlist's rules
    assert data[settings + 1] == 1
    data[settings + 1] = data[data.rindex(b"SLst") - 95] = 2  # checkrules
    path.write_bytes(data)
    edit_database(library, change_nothing)
    after = snapshot(library)
    assert next(iter(after.tracks.values()))["checked"] is True
    assert after.playlists[-1]["preferences"]["checkrules"] is True


def test_database_that_cannot_be_written(library: Path) -> None:
    """The error gives libgpod's reason."""

    def change(db: Database) -> TrackChanges:
        """Delete the folder that the copy is in."""
        shutil.rmtree(Path(copy_text(db._open_itdb().contents.filename)).parent)
        return NO_CHANGES

    before = files_in(library)
    with pytest.raises(DatabaseError, match=r"Could not write.*directory not found"):
        edit_database(library, change)
    assert files_in(library) == before


def test_errors_in_the_change_leave_the_ipod_alone(library: Path) -> None:
    """A mistake in the code that makes the change can't damage the iPod."""

    def fail(db: Database) -> TrackChanges:
        """Fail halfway through a change."""
        rename_first(db)
        raise RuntimeError("mistake")

    before = files_in(library)
    with pytest.raises(RuntimeError, match="mistake"):
        edit_database(library, fail)
    assert files_in(library) == before


def test_database_changed_by_another_program(library: Path) -> None:
    """A change made from old data doesn't replace newer data."""

    def change(db: Database) -> TrackChanges:
        """Let the iPod record a play while gonk is busy."""
        (library / ITUNES / "Play Counts").write_bytes(play_counts([1, 0, 0, 0]))
        return rename_first(db)

    before = snapshot(library)
    with pytest.raises(IpodFileError, match="changed in the meantime"):
        edit_database(library, change)
    assert snapshot(library).tracks.keys() == before.tracks.keys()
    assert "Play Counts" in read_database_files(library)


def test_no_backup_means_no_change(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The iPod is only written once its backup is safe."""

    def fail(*_: object) -> None:
        """Fail as if the computer's disk were full."""
        raise OSError(errno.ENOSPC, "No space left on device")

    before = files_in(library)
    monkeypatch.setattr(os, "fsync", fail)
    with pytest.raises(OSError, match="No space"):
        edit_database(library, rename_first)
    assert files_in(library) == before


def test_tracks_with_the_same_id(library: Path) -> None:
    """gonk couldn't tell whether one of them got lost."""

    def duplicate(db: Database) -> TrackChanges:
        """Give two tracks the same ID."""
        first, second, *_ = tracks_in(db)
        second.dbid = first.dbid
        return NO_CHANGES

    before = files_in(library)
    with pytest.raises(DatabaseError, match="same ID"):
        edit_database(library, duplicate)
    assert files_in(library) == before


@pytest.mark.parametrize("model", ["M8976", "M9245", "P9282", "M9160", "P9803"])
def test_supported_models(library: Path, model: str) -> None:
    """The 3rd gen, 4th gen and both Minis can be written."""
    (library / "iPod_Control/Device/SysInfo").write_text(f"ModelNumStr: {model}\n")
    assert edit_database(library, change_nothing)


@pytest.mark.parametrize("sysinfo", ["ModelNumStr: M9829\n", "ModelNumStr: MA002\n", "", None])
def test_other_models_are_refused(library: Path, sysinfo: str | None) -> None:
    """An iPod with a colour screen, or one that doesn't say what it is, isn't written."""
    path = library / "iPod_Control/Device/SysInfo"
    path.unlink()
    if sysinfo is not None:
        path.write_text(sysinfo)
    before = files_in(library)
    with pytest.raises(EditError, match="3rd gen, 4th gen and Mini"):
        edit_database(library, change_nothing)
    assert files_in(library) == before


def test_ipod_without_a_database(library: Path) -> None:
    """The error says how to get one back."""
    (library / ITUNES / "iTunesDB").unlink()
    with pytest.raises(EditError, match="gonk restore"):
        edit_database(library, change_nothing)


@pytest.mark.parametrize("error", [OSError(errno.EIO, "Input/output error"), None])
def test_ipod_unplugged_during_the_change(
    library: Path, monkeypatch: pytest.MonkeyPatch, error: OSError | None
) -> None:
    """If gonk can't tell what is on the iPod, the error names the backup.

    The iPod can stop answering, or its folder can disappear.
    """

    def fail(*_: object) -> None:
        """Fail as if the iPod were gone."""
        raise error or OSError(errno.ENOENT, "No such file or directory")

    def unplug(*_: object) -> None:
        """Make every later read fail too."""
        if error:
            monkeypatch.setattr("gonk.edit.read_database_files", fail)
        else:
            shutil.rmtree(library / "iPod_Control")
        fail()

    monkeypatch.setattr("gonk.edit.replace_database_files", unplug)
    with pytest.raises(EditError, match="may already have the change") as raised:
        edit_database(library, rename_first)
    [saved] = backup.list_backups([])
    assert str(raised.value).endswith(f"backed up as {saved.name}")
