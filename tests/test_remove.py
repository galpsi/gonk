import errno
import io
import re
import sys
from ctypes import POINTER, cast
from pathlib import Path
from typing import Any

import pytest
from audio_files import make_mp3
from conftest import add_tracks, writing_functions
from helpers import ITUNES, files_in, playlist_file, snapshot

from gonk.add import add_music
from gonk.backup import list_backups
from gonk.cli import main
from gonk.edit import EditError, edit_database
from gonk.gpod import Database, DatabaseError, TrackChanges
from gonk.gpod.structs import Itdb_Playlist, Itdb_Track
from gonk.gpod.values import list_addresses
from gonk.mapping import TagMapping
from gonk.remove import RemoveError, find_songs, remove_songs

MUSIC = "iPod_Control/Music"
SONGS: dict[str, dict[str, Any]] = {
    "joga": {"title": "Jóga", "artist": "Björk", "album": "Homogenic", "rating": 80},
    "hunter": {"title": "Hunter", "artist": "Björk", "album": "Homogenic", "playcount": 5},
    "hyperballad": {"title": "Hyperballad", "artist": "Björk", "album": "Post"},
    "roads": {"title": "Roads", "artist": "Portishead", "album": "Dummy"},
    "episode": {"title": "Episode", "artist": "Björk", "album": "Show", "mediatype": 4},
}


@pytest.fixture
def ipod(fake_ipod: Path) -> Path:
    """An iPod with songs and a podcast, which are all in one playlist."""
    tracks = [
        {**fields, "ipod_path": f":iPod_Control:Music:F00:{name}.mp3", "size": 1_500_000}
        for name, fields in SONGS.items()
    ]
    add_tracks(fake_ipod, tracks, "Favourites")
    for name in SONGS:
        song_file(fake_ipod, name).write_bytes(name.encode())
    return fake_ipod


@pytest.fixture
def terminal(monkeypatch: pytest.MonkeyPatch) -> io.StringIO:
    """A terminal to type answers in."""
    typed = io.StringIO()
    monkeypatch.setattr(typed, "isatty", lambda: True)
    monkeypatch.setattr(sys, "stdin", typed)
    return typed


def song_file(mountpoint: Path, name: str) -> Path:
    """Return where a song's music file is."""
    return mountpoint / MUSIC / f"F00/{name}.mp3"


def music_in(mountpoint: Path) -> set[str]:
    """Return the names of the songs that have a music file."""
    return {path.stem for path in files_in(mountpoint / MUSIC)}


def titles_in(mountpoint: Path) -> list[str]:
    """Return the titles in an iPod's library."""
    with Database.open(mountpoint) as db:
        return [track.title for track in db.tracks()]


def titles_found(mountpoint: Path, **wanted: str) -> list[str]:
    """Return the titles of the songs that a search finds."""
    return [song.title for song in find_songs(mountpoint, wanted).songs.values()]


def remove(mountpoint: Path, **wanted: str) -> Any:
    """Find songs and remove them."""
    return remove_songs(mountpoint, find_songs(mountpoint, wanted).songs)


def fail(*_: Any, **__: Any) -> Any:
    """Fail as a broken disk does."""
    raise OSError(errno.EIO, "Input/output error")


def set_path(mountpoint: Path, title: str, ipod_path: str) -> None:
    """Change where the database says that a song's music file is."""
    _, glib = writing_functions()

    def change(db: Database) -> TrackChanges:
        """Change the path of the song with this title."""
        [track_id] = [i for i, track in db.tracks_by_id().items() if track.title == title]
        for address in list_addresses(db._open_itdb().contents.tracks):
            track = cast(address, POINTER(Itdb_Track)).contents
            if track.dbid == track_id:
                track.ipod_path = glib.g_strdup(ipod_path.encode())
        return TrackChanges(edited=frozenset({track_id}))

    edit_database(mountpoint, change)


@pytest.mark.parametrize(
    ("wanted", "titles"),
    [
        ({"artist": "Björk"}, ["Jóga", "Hunter", "Hyperballad"]),
        ({"artist": "Björk", "album": "Homogenic"}, ["Jóga", "Hunter"]),
        ({"artist": "Björk", "title": "Roads"}, []),
        ({"artist": "BJÖRK", "title": "jóga"}, ["Jóga"]),
        ({"title": "Jo\u0301ga"}, ["Jóga"]),
        ({"title": " Jóga "}, ["Jóga"]),
        ({"artist": "Bj"}, []),
        ({"title": "Joga"}, []),
    ],
)
def test_finding_songs(ipod: Path, wanted: dict[str, str], titles: list[str]) -> None:
    """The whole text of every field has to match, apart from case, spaces at the ends,
    and how accents are stored.
    """
    assert titles_found(ipod, **wanted) == titles


def test_every_song_is_not_a_search(ipod: Path) -> None:
    """Without anything to search for, gonk doesn't offer to remove the whole library."""
    with pytest.raises(RemoveError, match="Choose the songs"):
        find_songs(ipod, {})


@pytest.mark.parametrize("text", ["", " "])
def test_empty_text_is_not_a_search(
    ipod: Path, capsys: pytest.CaptureFixture[str], text: str
) -> None:
    """An unset variable in a script can't remove every song without that tag."""
    set_path(ipod, "Roads", "")
    before = files_in(ipod)
    assert main(["rm", str(ipod), "--artist", "Björk", "--album", text, "--yes"]) == 1
    assert "The album to search for is empty" in capsys.readouterr().err
    assert files_in(ipod) == before


def test_removes_songs(ipod: Path) -> None:
    """The songs leave the library, the playlist and the disk, and nothing else changes."""
    before = snapshot(ipod)
    songs = find_songs(ipod, {"album": "Homogenic"}).songs
    result = remove_songs(ipod, songs)
    after = snapshot(ipod)
    assert result.backup
    assert result.files_left == []
    assert after == before.without(frozenset(songs))
    assert [len(playlist["members"]) for playlist in after.playlists] == [3, 3]
    assert music_in(ipod) == {"hyperballad", "roads", "episode"}


def test_song_that_is_twice_in_a_playlist(ipod: Path) -> None:
    """libgpod only takes a track out of a playlist once, but every entry has to go."""
    gpod, _ = writing_functions()
    with Database.open(ipod) as db:
        itdb = db._open_itdb().contents
        favourites = cast(list(list_addresses(itdb.playlists))[1], POINTER(Itdb_Playlist))
        roads = cast(list(list_addresses(itdb.tracks))[3], POINTER(Itdb_Track))
        gpod.itdb_playlist_add_track(favourites, roads, -1)
        db.write()
    assert len(snapshot(ipod).playlists[1]["members"]) == 6
    remove(ipod, title="Roads")
    assert [len(playlist["members"]) for playlist in snapshot(ipod).playlists] == [4, 4]


def test_playlists_stay_when_empty(ipod: Path) -> None:
    """A playlist isn't deleted along with its last song."""
    song = {"title": "Only", "ipod_path": ":iPod_Control:Music:F00:only.mp3"}
    add_tracks(ipod, [song], "Short")
    assert [len(playlist["members"]) for playlist in snapshot(ipod).playlists] == [6, 5, 1]
    remove(ipod, title="Only")
    with Database.open(ipod) as db:
        assert [(playlist.name, len(playlist.tracks)) for playlist in db.playlists()] == [
            ("TEST", 5),
            ("Favourites", 5),
            ("Short", 0),
        ]


def test_removing_an_unknown_track(ipod: Path) -> None:
    """A wrong ID is an error, not a crash in libgpod."""
    with Database.open(ipod) as db, pytest.raises(DatabaseError, match="isn't in"):
        db.remove_tracks([1])


def test_dry_run_only_reads(ipod: Path, data_home: Path) -> None:
    """A dry run checks the change, without writing anywhere."""
    before = files_in(ipod)
    songs = find_songs(ipod, {"artist": "Björk"}).songs
    assert remove_songs(ipod, songs, dry_run=True).backup is None
    assert files_in(ipod) == before
    assert not data_home.exists()


@pytest.mark.parametrize("step", ["save_backup", "replace_database_files"])
def test_failure_keeps_the_music(ipod: Path, step: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """If the database can't be replaced, everything stays as it was."""
    before = files_in(ipod)
    monkeypatch.setattr(f"gonk.edit.{step}", fail)
    with pytest.raises(RemoveError, match=r"error\. No music files were deleted, .*gonk restore"):
        remove(ipod, artist="Björk")
    assert files_in(ipod) == before


def test_songs_that_changed_after_the_search(ipod: Path) -> None:
    """Only what the user agreed to is removed."""
    songs = find_songs(ipod, {"title": "Roads"}).songs
    set_path(ipod, "Roads", ":iPod_Control:Music:F00:other.mp3")
    before = files_in(ipod)
    with pytest.raises(RemoveError, match="changed in the meantime"):
        remove_songs(ipod, songs)
    assert files_in(ipod) == before


def test_song_without_a_music_file(ipod: Path) -> None:
    """A song that can't play can be removed too."""
    song_file(ipod, "roads").unlink()
    assert remove(ipod, title="Roads").files_left == []
    assert "Roads" not in titles_in(ipod)


def test_file_that_another_song_uses(ipod: Path) -> None:
    """The iPod's disk ignores case, so a path with other capitals is the same file."""
    set_path(ipod, "Hunter", ":iPod_Control:Music:F00:ROADS.mp3")
    assert remove(ipod, title="Roads").files_left == []
    assert "roads" in music_in(ipod)


@pytest.mark.parametrize(
    "path", ["iPod_Control:Music:F00:roads.mp3", ":iPod_Control:Music::F00:roads.mp3"]
)
def test_file_that_another_song_spells_differently(ipod: Path, path: str) -> None:
    """Other programs can write the same path with other colons."""
    set_path(ipod, "Hunter", path)
    remove(ipod, title="Roads")
    assert "roads" in music_in(ipod)


def test_names_that_only_look_alike(ipod: Path) -> None:
    """The iPod's disk has different files for "ß" and "ss"."""
    for title, name in (("Roads", "Straße"), ("Hunter", "Strasse")):
        song_file(ipod, name).touch()
        set_path(ipod, title, f":iPod_Control:Music:F00:{name}.mp3")
    assert remove(ipod, title="Roads").files_left == []
    assert "Straße" not in music_in(ipod)
    assert "Strasse" in music_in(ipod)


@pytest.mark.parametrize(
    "ipod_path",
    [":iPod_Control:Music:..:iTunes:iTunesDB", ":iPod_Control:Music:F00:link.mp3"],
)
def test_file_outside_the_music_folder(ipod: Path, tmp_path: Path, ipod_path: str) -> None:
    """A damaged database can't make gonk delete anything but music."""
    precious = tmp_path / "precious.mp3"
    precious.write_bytes(b"precious")
    song_file(ipod, "link").symlink_to(precious)
    set_path(ipod, "Roads", ipod_path)
    assert len(remove(ipod, title="Roads").files_left) == 1
    assert (ipod / ITUNES / "iTunesDB").exists()
    assert song_file(ipod, "link").exists()
    assert precious.exists()


def test_song_without_a_path(ipod: Path) -> None:
    """Such a song has no file to delete or report."""
    set_path(ipod, "Roads", "")
    assert remove(ipod, title="Roads").files_left == []


def test_file_that_cannot_be_deleted(
    ipod: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The other files are still deleted, and the user hears which one is left."""
    unlink = Path.unlink

    def fail_on_joga(path: Path, missing_ok: bool = False) -> None:
        """Refuse to delete one song."""
        if path.stem == "joga":
            fail()
        unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", fail_on_joga)
    assert main(["rm", str(ipod), "--artist", "Björk", "--yes"]) == 1
    output = capsys.readouterr().out
    assert "Removed 3 tracks." in output
    assert output.endswith(f"take up space:\n  {song_file(ipod, 'joga')}\n")
    assert music_in(ipod) == {"joga", "roads", "episode"}


def test_ipod_unplugged_before_deleting(ipod: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a database to check, no file is deleted, and all are reported."""
    songs = find_songs(ipod, {"album": "Homogenic"}).songs
    monkeypatch.setattr("gonk.music_files.open_ipod", fail)
    result = remove_songs(ipod, songs)
    assert result.files_left == [song_file(ipod, "joga"), song_file(ipod, "hunter")]
    assert music_in(ipod) == SONGS.keys()


def test_ipod_unplugged_while_deleting(ipod: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Files that can't be found any more aren't reported as deleted."""
    songs = find_songs(ipod, {"album": "Homogenic"}).songs
    unlink = Path.unlink

    def unplug(path: Path, missing_ok: bool = False) -> None:
        """Delete a song, and then take the whole iPod away."""
        unlink(path, missing_ok=missing_ok)
        if path.stem == "joga":
            ipod.rename(ipod.with_name("unplugged"))

    monkeypatch.setattr(Path, "unlink", unplug)
    assert song_file(ipod, "hunter") in remove_songs(ipod, songs).files_left


def test_disk_that_cannot_be_read(ipod: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A disk error doesn't count as a missing file."""
    songs = find_songs(ipod, {"title": "Roads"}).songs
    lstat = Path.lstat

    def fail_on_roads(path: Path) -> Any:
        """Fail to read about one song."""
        return fail() if path.stem == "roads" else lstat(path)

    monkeypatch.setattr(Path, "lstat", fail_on_roads)
    assert remove_songs(ipod, songs).files_left == [song_file(ipod, "roads")]


def test_ctrl_c_while_deleting(ipod: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The user still hears which files are left."""
    set_path(ipod, "Hunter", ":iPod_Control:Music:F01:hunter.mp3")
    songs = find_songs(ipod, {"album": "Homogenic"}).songs
    unlink = Path.unlink

    def interrupt(path: Path, missing_ok: bool = False) -> None:
        """Press Ctrl+C at the second song."""
        if path.stem == "hunter":
            raise KeyboardInterrupt
        unlink(path, missing_ok=missing_ok)

    song_file(ipod, "hunter").rename(ipod / MUSIC / "F01/hunter.mp3")
    monkeypatch.setattr(Path, "unlink", interrupt)
    assert remove_songs(ipod, songs).files_left == [ipod / MUSIC / "F01/hunter.mp3"]


def test_deletions_reach_the_disk(ipod: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """If the folder can't be synced, its files could come back after unplugging the iPod."""
    monkeypatch.setattr("gonk.music_files.sync_folder", fail)
    assert remove(ipod, title="Roads").files_left == [song_file(ipod, "roads")]


def test_failure_after_the_database_was_replaced(
    ipod: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The music stays, so restoring the backup undoes everything."""
    before = snapshot(ipod)
    with monkeypatch.context() as patch:
        patch.setattr("gonk.ipod_files._delete_temporary", fail)
        with pytest.raises(RemoveError, match=r"may already have .* gonk restore brings them back"):
            remove(ipod, title="Roads")
    assert "Roads" not in titles_in(ipod)
    assert music_in(ipod) == SONGS.keys()
    [saved] = [saved for saved in list_backups([]) if saved.is_automatic]
    assert main(["restore", str(ipod), "--from", saved.name]) == 0
    assert snapshot(ipod) == before


def test_removed_song_can_be_added_again(ipod: Path, tmp_path: Path) -> None:
    """After a song is removed, `gonk add` no longer skips it."""
    source = str(make_mp3(tmp_path / "song.mp3"))
    mapping = TagMapping({"title": "New", "artist": "Someone"})
    add_music(ipod, [source], mapping)
    assert add_music(ipod, [source], mapping).skipped == [source]
    remove(ipod, artist="Someone")
    assert music_in(ipod) == SONGS.keys()
    assert len(add_music(ipod, [source], mapping).tracks) == 1


def test_other_ipods_are_refused_before_asking(
    ipod: Path, terminal: io.StringIO, capsys: pytest.CaptureFixture[str]
) -> None:
    """There is no point in asking about something that can't be done."""
    (ipod / "iPod_Control/Device/SysInfo").write_text("ModelNumStr: MA002\n")
    with pytest.raises(EditError, match="can only change"):
        remove_songs(ipod, find_songs(ipod, {"title": "Roads"}).songs, dry_run=True)
    assert main(["rm", str(ipod), "--title", "Roads"]) == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert "can only change" in output.err


def test_rm_dry_run(ipod: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The dry run lists the songs and the space they take."""
    before = files_in(ipod)
    assert main(["rm", str(ipod), "--artist", "björk", "--dry-run"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Podcasts that match are left alone: 1 track",
        "Songs to remove: 3 tracks, about 5 MB",
        "  Björk - Homogenic - Jóga",
        "  Björk - Homogenic - Hunter",
        "  Björk - Post - Hyperballad",
        "Nothing was changed.",
    ]
    assert files_in(ipod) == before


@pytest.mark.parametrize("answer", ["y\n", " YES \n"])
def test_rm_after_yes(
    ipod: Path, terminal: io.StringIO, answer: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """The songs are only removed after a yes, with a warning first."""
    terminal.write(answer)
    terminal.seek(0)
    assert main(["rm", str(ipod), "--title", "Roads"]) == 0
    output = capsys.readouterr().out
    assert "Portishead - Dummy - Roads" in output
    assert output.index("deleted for good") < output.index("Remove these songs?")
    [saved] = list_backups([])
    assert re.search(rf"Removed 1 track\.\n.*backed up as {saved.name}\.\n$", output)
    assert "roads" not in music_in(ipod)


@pytest.mark.parametrize("answer", ["", "\n", "n\n", "yep\n"])
def test_rm_after_no(
    ipod: Path, terminal: io.StringIO, answer: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Anything else means no, also when the input ends."""
    before = files_in(ipod)
    terminal.write(answer)
    terminal.seek(0)
    assert main(["rm", str(ipod), "--title", "Roads"]) == 1
    assert capsys.readouterr().out.endswith("Nothing was changed.\n")
    assert files_in(ipod) == before


def test_rm_interrupted_while_asking(
    ipod: Path, terminal: io.StringIO, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ctrl+C at the question is a no."""

    def interrupt(_: str) -> str:
        """Do what Ctrl+C does."""
        raise KeyboardInterrupt

    before = files_in(ipod)
    monkeypatch.setattr("builtins.input", interrupt)
    assert main(["rm", str(ipod), "--title", "Roads"]) == 1
    assert files_in(ipod) == before


def test_rm_without_a_terminal(
    ipod: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A script has to say --yes, because a pipe could hold anything."""
    before = files_in(ipod)
    monkeypatch.setattr(sys, "stdin", io.StringIO("y\n"))
    assert main(["rm", str(ipod), "--title", "Roads"]) == 1
    assert "Use --yes" in capsys.readouterr().err
    assert files_in(ipod) == before
    assert main(["rm", str(ipod), "--title", "Roads", "--yes"]) == 0
    assert "Roads" not in titles_in(ipod)


@pytest.mark.parametrize(
    ("options", "exit_code", "message"),
    [
        (["--title", "Nothing"], 0, "No songs match. Nothing was changed."),
        (["--title", "Episode"], 0, "left alone: 1 track\nNo songs match."),
        ([], 1, "Choose the songs by artist, album or title"),
    ],
)
def test_rm_without_songs(
    ipod: Path,
    options: list[str],
    exit_code: int,
    message: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """If there is nothing to remove, nothing changes, even with --yes."""
    before = files_in(ipod)
    assert main(["rm", str(ipod), "--yes", *options]) == exit_code
    output = capsys.readouterr()
    assert message in output.out + output.err
    assert files_in(ipod) == before


def test_rm_names_playlists_that_are_not_kept(
    ipod: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """As with `gonk add`, leftover on-the-go playlists only stay in the backup."""
    (ipod / ITUNES / "OTGPlaylistInfo_3").write_bytes(playlist_file(0))
    assert main(["rm", str(ipod), "--title", "Roads", "--dry-run"]) == 0
    assert "aren't kept on the iPod: OTGPlaylistInfo_3." in capsys.readouterr().out
