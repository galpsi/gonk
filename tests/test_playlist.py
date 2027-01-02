import os
from ctypes import POINTER, cast
from pathlib import Path
from typing import Any

import pytest
from conftest import add_tracks, writing_functions
from helpers import ITUNES, files_in, playlist_file, snapshot

from gonk.cli import main
from gonk.gpod import Database, DatabaseError
from gonk.gpod.structs import Itdb_Playlist, Itdb_Track
from gonk.gpod.values import list_addresses
from gonk.playlist import PlaylistError, add_songs_to_playlist
from gonk.remove import find_songs

SONGS: list[dict[str, Any]] = [
    {"title": "Roads", "artist": "Portishead", "album": "Dummy", "track_nr": 8, "rating": 80},
    {"title": "Strangers", "artist": "Portishead", "album": "Dummy", "track_nr": 3},
    {"title": "Jóga", "artist": "Björk", "album": "Homogenic", "track_nr": 2, "playcount": 5},
    {"title": "Episode", "artist": "Portishead", "album": "Show", "mediatype": 4},
]


@pytest.fixture
def ipod(fake_ipod: Path) -> Path:
    """An iPod with three songs and a podcast, which are all in Favourites, in this order."""
    add_tracks(fake_ipod, SONGS, "Favourites")
    return fake_ipod


def create_playlist(mountpoint: Path, name: str, *, is_smart: bool = False) -> None:
    """Create an empty playlist, as another program would."""
    gpod, _ = writing_functions()
    with Database.open(mountpoint) as db:
        playlist = gpod.itdb_playlist_new(name.encode(), is_smart)
        gpod.itdb_playlist_add(db._open_itdb(), playlist, -1)
        db.write()


def create_podcast_playlist(mountpoint: Path) -> None:
    """Create the playlist that programs put podcasts in."""
    create_playlist(mountpoint, "Podcasts")
    with Database.open(mountpoint) as db:
        *_, address = list_addresses(db._open_itdb().contents.playlists)
        cast(address, POINTER(Itdb_Playlist)).contents.podcastflag = 1
        db.write()


def titles_by_playlist(mountpoint: Path) -> list[tuple[str, list[str]]]:
    """Return the name of each playlist, and the titles in it."""
    with Database.open(mountpoint) as db:
        tracks = db.tracks_by_id()
        return [
            (playlist.name, [tracks[track_id].title for track_id in playlist.track_ids])
            for playlist in db.playlists()
        ]


def test_ls(ipod: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """It lists every playlist except the library, without changing anything."""
    create_playlist(ipod, "Top rated", is_smart=True)
    create_podcast_playlist(ipod)
    before = files_in(ipod)
    assert main(["playlist", "ls", str(ipod)]) == 0
    assert capsys.readouterr().out == (
        "Favourites: 4 tracks\n"
        "Top rated: 0 tracks (smart playlist)\n"
        "Podcasts: 0 tracks (podcasts)\n"
    )
    assert files_in(ipod) == before


def test_ls_with_a_name(ipod: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The songs are listed in the order of the playlist, as often as they are in it."""
    with Database.open(ipod) as db:
        favourites = db.playlists()[1]
        db.add_to_playlist(favourites.playlist_id, [favourites.track_ids[0]] * 6)
        db.write()
    assert main(["playlist", "ls", str(ipod), " FAVOURITES "]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Favourites: 10 tracks",
        "   1. Portishead - Dummy - Roads",
        "   2. Portishead - Dummy - Strangers",
        "   3. Björk - Homogenic - Jóga",
        "   4. Portishead - Show - Episode",
        *[f"  {number:2}. Portishead - Dummy - Roads" for number in range(5, 11)],
    ]


def test_ls_with_a_name_that_two_playlists_have(
    ipod: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Both are shown, because nothing is changed."""
    create_playlist(ipod, "Road trip")
    create_playlist(ipod, "road trip", is_smart=True)
    assert main(["playlist", "ls", str(ipod), "Road trip"]) == 0
    assert capsys.readouterr().out == "Road trip: 0 tracks\nroad trip: 0 tracks (smart playlist)\n"


@pytest.mark.parametrize("name", ["Raod trip", "TEST", ""])
def test_ls_without_a_match(ipod: Path, capsys: pytest.CaptureFixture[str], name: str) -> None:
    """TEST is the library, which `gonk ls` shows."""
    assert main(["playlist", "ls", str(ipod), name]) == 1
    assert f"The iPod has no playlist called {name}" in capsys.readouterr().err


def test_ls_with_two_tracks_with_the_same_id(
    ipod: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """It can't tell which song is in the playlist, so it doesn't list the wrong one."""
    with Database.open(ipod) as db:
        roads, strangers = [
            cast(address, POINTER(Itdb_Track)).contents
            for address in list_addresses(db._open_itdb().contents.tracks)
        ][:2]
        strangers.dbid = roads.dbid
        db.write()
    assert main(["playlist", "ls", str(ipod), "Favourites"]) == 1
    assert "Two tracks in the iPod database have the same ID" in capsys.readouterr().err


def test_ls_without_playlists(fake_ipod: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """An iPod always has a library, but it may have no other playlists."""
    assert main(["playlist", "ls", str(fake_ipod)]) == 0
    assert capsys.readouterr().out == "No playlists\n"


def test_new_playlist(ipod: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The songs are sorted, podcasts are left alone, and the undo command works."""
    before = snapshot(ipod)
    assert main(["playlist", "add", str(ipod), " Road trip ", "--artist", "portishead"]) == 0
    output = capsys.readouterr().out
    assert output.startswith(
        "Podcasts that match are left alone: 1 track\n"
        'Created the playlist "Road trip" and added 2 tracks:\n'
        "  Portishead - Dummy - Strangers\n"
        "  Portishead - Dummy - Roads\n"
        "To undo this: gonk restore "
    )
    after = snapshot(ipod)
    assert titles_by_playlist(ipod)[-1] == ("Road trip", ["Strangers", "Roads"])
    assert (after.tracks, after.playlists[:-1]) == (before.tracks, before.playlists)
    assert main(output.split("To undo this: gonk ")[1].split()) == 0
    assert snapshot(ipod) == before


def test_existing_playlist(ipod: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Songs go at the end, and those that the playlist has aren't added again."""
    main(["playlist", "add", str(ipod), "Road trip", "--title", "Roads"])
    capsys.readouterr()
    assert main(["playlist", "add", str(ipod), "ROAD TRIP", "--album", "Dummy"]) == 0
    assert capsys.readouterr().out.startswith(
        "Already in the playlist: 1 track\n"
        'Added 1 track to the playlist "Road trip":\n'
        "  Portishead - Dummy - Strangers\n"
        "To undo this: "
    )
    assert titles_by_playlist(ipod)[2:] == [("Road trip", ["Roads", "Strangers"])]
    before = files_in(ipod)
    assert main(["playlist", "add", str(ipod), "Road trip", "--album", "Dummy"]) == 0
    assert capsys.readouterr().out == "Already in the playlist: 2 tracks\nNothing was changed.\n"
    assert files_in(ipod) == before


@pytest.mark.parametrize(
    ("name", "action"),
    [
        ("Road trip", 'Would create the playlist "Road trip" and add 1 track:'),
        ("Short", 'Would add 1 track to the playlist "Short":'),
    ],
)
def test_dry_run(
    ipod: Path, capsys: pytest.CaptureFixture[str], data_home: Path, name: str, action: str
) -> None:
    """It says what would happen, but changes nothing and makes no backup."""
    create_playlist(ipod, "Short")
    before = files_in(ipod)
    assert main(["playlist", "add", str(ipod), name, "--title", "Jóga", "--dry-run"]) == 0
    assert capsys.readouterr().out == (
        f"{action}\n  Björk - Homogenic - Jóga\nNothing was changed.\n"
    )
    assert files_in(ipod) == before
    assert not data_home.exists()


def test_no_songs_match(ipod: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A typing mistake doesn't leave an empty playlist behind."""
    before = files_in(ipod)
    assert main(["playlist", "add", str(ipod), "Road trip", "--title", "Raods"]) == 0
    assert capsys.readouterr().out == "No songs match. Nothing was changed.\n"
    assert files_in(ipod) == before


def test_playlist_with_the_name_of_the_ipod(ipod: Path) -> None:
    """The library has the iPod's name, but it is never the playlist that is meant."""
    main(["playlist", "add", str(ipod), "TEST", "--title", "Jóga"])
    main(["playlist", "add", str(ipod), "TEST", "--title", "Roads"])
    library, _, *others = titles_by_playlist(ipod)
    assert library == ("TEST", ["Roads", "Strangers", "Jóga", "Episode"])
    assert others == [("TEST", ["Jóga", "Roads"])]


def test_smart_playlist(ipod: Path) -> None:
    """The iPod or iTunes would drop the songs again."""
    create_playlist(ipod, "Top rated", is_smart=True)
    assert_refused(ipod, "Top rated", "is a smart playlist")


def test_podcast_playlist(ipod: Path) -> None:
    """Songs don't belong there."""
    create_podcast_playlist(ipod)
    assert_refused(ipod, "Podcasts", "is the playlist for podcasts")


def test_two_playlists_with_the_same_name(ipod: Path) -> None:
    """gonk doesn't guess which one is meant."""
    create_playlist(ipod, "Road trip")
    create_playlist(ipod, "road trip")
    assert_refused(ipod, "Road trip", "2 playlists called Road trip")


def test_two_playlists_with_the_same_id(ipod: Path) -> None:
    """The song could end up in the other one, and the check before saving wouldn't notice."""
    create_playlist(ipod, "One")
    create_playlist(ipod, "Two")
    with Database.open(ipod) as db:
        one, two = [
            cast(address, POINTER(Itdb_Playlist)).contents
            for address in list_addresses(db._open_itdb().contents.playlists)
        ][-2:]
        two.id = one.id
        db.write()
    assert_refused(ipod, "Two", "2 playlists with the same ID")


def test_name_that_is_not_text(ipod: Path) -> None:
    """A name with bytes that aren't UTF-8 is stored with a "?", and found again."""
    for title in ("Jóga", "Roads"):
        main(["playlist", "add", str(ipod), os.fsdecode(b"caf\xe9"), "--title", title])
    assert titles_by_playlist(ipod)[2:] == [("caf?", ["Jóga", "Roads"])]


def test_empty_name(ipod: Path) -> None:
    """An unset variable in a script doesn't create a playlist without a name."""
    assert_refused(ipod, " ", "needs a name")


def assert_refused(mountpoint: Path, name: str, message: str) -> None:
    """Check that a song can't be added to a playlist, and that the iPod stays the same."""
    before = files_in(mountpoint)
    songs = find_songs(mountpoint, {"title": "Roads"}).songs
    with pytest.raises((PlaylistError, DatabaseError), match=message):
        add_songs_to_playlist(mountpoint, name, songs)
    assert files_in(mountpoint) == before


def test_songs_that_changed_in_the_meantime(ipod: Path) -> None:
    """The songs that were found have to be the ones that are added."""
    songs = find_songs(ipod, {"title": "Roads"}).songs
    [track_id] = songs
    with Database.open(ipod) as db:
        db.remove_tracks([track_id])
        db.write()
    with pytest.raises(PlaylistError, match="changed in the meantime"):
        add_songs_to_playlist(ipod, "Road trip", songs)


def test_on_the_go_playlist(ipod: Path) -> None:
    """One that the iPod has just saved can be used too, though its ID isn't settled yet."""
    (ipod / ITUNES / "OTGPlaylistInfo").write_bytes(playlist_file(2))
    [*_, (name, titles)] = titles_by_playlist(ipod)
    assert titles == ["Jóga"]
    assert main(["playlist", "add", str(ipod), name, "--title", "Roads"]) == 0
    assert titles_by_playlist(ipod)[-1] == (name, ["Jóga", "Roads"])
