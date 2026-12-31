import shutil
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from audio_files import make_m4a
from conftest import add_tracks
from helpers import ITUNES, files_in, playlist_file, snapshot
from mutagen.easymp4 import EasyMP4

from gonk import update
from gonk.cli import main
from gonk.edit import EditError
from gonk.gpod import Database
from gonk.mapping import TagMapping
from gonk.matching import match_songs
from gonk.source_record import SourceRecord, read_record
from gonk.update import UpdateError, update_songs

IDS = ["0x000A27"]
PLAIN = TagMapping({})
NEW_SORT_ARTIST = "     1  only the sort artist, so that the iPod doesn't list an artist twice\n"
YEAR_FIRST = "album=[$year(%date%): ]%album%"


@pytest.fixture
def ipod(fake_ipod: Path) -> Path:
    """An iPod with a song that gonk didn't add, and a podcast. Both are in a playlist."""
    (fake_ipod / "iPod_Control/Device/SysInfo").write_text(
        "ModelNumStr: M9800\nFirewireGuid: 0x000A27\n"
    )
    roads = {"title": "Roads", "artist": "Portishead", "album": "Dummy", "year": 1994}
    details = {"rating": 80, "playcount": 5, "tracklen": 200_000, "genre": "Trip Hop"}
    add_tracks(
        fake_ipod, [{**roads, **details}, {**roads, **details, "mediatype": 4}], "Favourites"
    )
    return fake_ipod


@pytest.fixture
def music(tmp_path: Path) -> Path:
    """A folder with the music file of the song that is on the iPod."""
    folder = tmp_path / "music"
    folder.mkdir()
    make_song(folder, "Roads", artist="Portishead", album="Dummy", date="1994", genre="Trip Hop")
    return folder


def make_song(folder: Path, title: str, **tags: str) -> str:
    """Create an M4A file, by Björk unless told otherwise."""
    path = make_m4a(folder / f"{title}.m4a", seconds=200)
    audio = EasyMP4(path)
    audio.update({"title": title, "artist": "Björk", "album": "Homogenic", "date": "1997", **tags})
    audio.save()
    return str(path)


def change_tag(path: str | Path, **tags: str) -> None:
    """Change the tags of a music file."""
    audio = EasyMP4(path)
    audio.update(tags)
    audio.save()


def albums_in(mountpoint: Path) -> dict[str, str]:
    """Return the album of each song on the iPod, by title."""
    with Database.open(mountpoint) as db:
        return {track.title: track.album for track in db.tracks() if not track.is_podcast}


def test_one_run_after_a_mapping_change(ipod: Path, music: Path) -> None:
    """All songs are found, also if gonk add ran in between, and whichever mapping they had."""
    joga, hunter = make_song(music, "Jóga"), make_song(music, "Hunter")
    main(["add", str(ipod), joga])
    main(["add", str(ipod), hunter, "--map", YEAR_FIRST])
    assert main(["update", str(ipod), str(music), "--map", YEAR_FIRST]) == 0
    assert albums_in(ipod) == {
        "Roads": "1994: Dummy",
        "Jóga": "1997: Homogenic",
        "Hunter": "1997: Homogenic",
    }


def test_only_tags_change(ipod: Path, music: Path) -> None:
    """Play counts, ratings, playlists, podcasts and music files stay the same."""
    before, music_before = snapshot(ipod), files_in(ipod / "iPod_Control/Music")
    result = update_songs(ipod, [str(music)], TagMapping({"album": "New", "genre": ""}))
    after = snapshot(ipod)
    song_id, podcast_id = before.tracks
    changes = {"album": "New", "genre": ""}
    assert after.tracks[song_id] == {**before.tracks[song_id], **changes}
    assert after.tracks[podcast_id] == before.tracks[podcast_id]
    assert after.playlists == before.playlists
    assert files_in(ipod / "iPod_Control/Music") == music_before
    assert result.backup


def test_audiobook_stays_an_audiobook(fake_ipod: Path, tmp_path: Path) -> None:
    """Only its tags change, so the iPod still remembers where the user stopped listening."""
    (fake_ipod / "iPod_Control/Device/SysInfo").write_text("ModelNumStr: M9800\n")
    tags = {"title": "Chapter 1", "artist": "Björk", "album": "Homogenic", "year": 1997}
    position = {"mediatype": 8, "remember_playback_position": 1, "bookmark_time": 1234}
    add_tracks(fake_ipod, [{**tags, **position, "tracklen": 200_000}], "Books")
    [before] = snapshot(fake_ipod).tracks.values()
    Path(make_song(tmp_path, "Chapter 1")).rename(tmp_path / "1.m4b")
    update_songs(fake_ipod, [str(tmp_path)], TagMapping({"album": "New"}))
    [after] = snapshot(fake_ipod).tracks.values()
    assert after == {**before, "album": "New"}


def test_second_run_changes_nothing(
    ipod: Path, music: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """It needs no folder either, because gonk now knows the music file."""
    main(["update", str(ipod), str(music), "--map", YEAR_FIRST])
    before = files_in(ipod)
    capsys.readouterr()
    assert main(["update", str(ipod), "--map", YEAR_FIRST]) == 0
    assert capsys.readouterr().out == (
        "No tags to change. The iPod was not changed.\nNot updated:\n     1  nothing to change\n"
    )
    assert files_in(ipod) == before


def test_first_run_remembers_songs_that_stay_the_same(ipod: Path, music: Path) -> None:
    """A later mapping change can then be applied without giving the folder."""
    assert not update_songs(ipod, [str(music)], PLAIN).songs
    update_songs(ipod, [], TagMapping({"title": "New", "artist": "New", "album": "New"}))
    assert albums_in(ipod) == {"New": "New"}


def test_corrected_tags(ipod: Path, music: Path) -> None:
    """The mapping can stay the same while the tags in the music file change."""
    update_songs(ipod, [str(music)], PLAIN)
    change_tag(music / "Roads.m4a", title="Roads (Live)", album="Roseland")
    update_songs(ipod, [], PLAIN)
    assert albums_in(ipod) == {"Roads (Live)": "Roseland"}


def test_dry_run_only_reads(ipod: Path, music: Path, data_home: Path) -> None:
    """Neither the iPod nor gonk's own files change, but the changes are listed."""
    before = files_in(ipod)
    result = update_songs(ipod, [str(music)], TagMapping({"album": "New"}), dry_run=True)
    [song] = result.songs
    assert (song.before.album, song.after.album) == ("Dummy", "New")
    assert result.backup is None
    assert files_in(ipod) == before
    assert not data_home.exists()


def rename_song(mountpoint: Path, **tags: str) -> None:
    """Change the tags of the first song on the iPod, as another program could."""
    with Database.open(mountpoint) as db:
        track_id, track = next(iter(db.tracks_by_id().items()))
        db.change_tags({track_id: replace(track, **tags)})  # type: ignore[arg-type]
        db.write()


def test_space_at_the_end(ipod: Path, music: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The song is found without --old-map, and quotes show the space that is taken away."""
    rename_song(ipod, title="Roads ")
    main(["update", str(ipod), str(music)])
    assert 'Title:\n     1  "Roads " → "Roads"\n' in capsys.readouterr().out
    assert albums_in(ipod) == {"Roads": "Dummy"}


def test_other_capital_letters(ipod: Path, music: Path) -> None:
    """The song is found without --old-map, and gets the capital letters of the file."""
    rename_song(ipod, title="ROADS", artist="portishead", album="dummy")
    update_songs(ipod, [str(music)], PLAIN)
    assert albums_in(ipod) == {"Roads": "Dummy"}


def test_unknown_mapping(ipod: Path, music: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Songs from another program can have tags that gonk can't explain, until it gets a hint."""
    rename_song(ipod, album="1994 Dummy")
    command = ["update", str(ipod), str(music), "--map", YEAR_FIRST]
    assert main(command) == 0
    output = capsys.readouterr().out
    assert "Music file not found:\n  Portishead - 1994 Dummy - Roads\n" in output
    assert "--old-map" in output
    assert main([*command, "--old-map", "album=%date% %album%"]) == 0
    assert "     1  1994 Dummy → 1994: Dummy" in capsys.readouterr().out
    albums = [scripts["album"] for scripts in read_record(IDS).mappings]
    assert albums == ["%date% %album%", "[$year(%date%): ]%album%"]


def test_mappings_are_remembered(ipod: Path, music: Path) -> None:
    """A song that gonk didn't add is found with a mapping that gonk add used on this iPod."""
    rename_song(ipod, album="1994: Dummy")
    main(["add", str(ipod), make_song(music, "Hunter"), "--map", YEAR_FIRST])
    main(["update", str(ipod), str(music), "--map", "album=[$year(%date%) - ]%album%"])
    assert albums_in(ipod) == {"Roads": "1994 - Dummy", "Hunter": "1997 - Homogenic"}


def test_old_script_for_one_field(ipod: Path, music: Path, config_file: Path) -> None:
    """The other fields of the old mapping are the same as now, also those in the config file."""
    config_file.write_text('[mapping]\nartist = "$upper(%artist%)"\n')
    rename_song(ipod, title="Roads!", artist="PORTISHEAD", album="1994 Dummy")
    command = ["update", str(ipod), str(music), "--map", "title=%title%!"]
    assert main([*command, "--old-map", "album=%date% %album%"]) == 0
    assert albums_in(ipod) == {"Roads!": "Dummy"}


def test_command(ipod: Path, music: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The command lists each change with the old and the new value, and how to undo it."""
    (music / "bad.mp3").write_bytes(b"not music")
    make_song(music, "Hunter")
    options = ["--map", YEAR_FIRST, "--map", "genre=", "--map", "compilation=1"]
    command = ["update", str(ipod), str(music), *options]
    changes = (
        "     1  all tags, from their music files\n"
        "Album:\n     1  Dummy → 1994: Dummy\n"
        "Genre:\n     1  Trip Hop → (empty)\n"
        "Compilation:\n     1  no → yes\n"
    )
    before = snapshot(ipod)
    assert main([*command, "--dry-run"]) == 0
    output = capsys.readouterr().out
    unreadable = f"Files that can't be read:\n  {music}/bad.mp3: "
    assert output.startswith(f"Would update 1 of 1 track:\n{changes}{unreadable}")
    assert output.endswith("\nNothing was changed.\n")
    assert main(command) == 0
    output = capsys.readouterr().out
    assert output.startswith(f"Updated 1 of 1 track:\n{changes}{unreadable}")
    undo = output.split("To undo this: gonk ")[1].splitlines()[0]
    assert main(undo.split()) == 0
    assert snapshot(ipod) == before


def test_numbers_without_a_value(
    ipod: Path, music: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The database has 0 where a number is missing."""
    change_tag(music / "Roads.m4a", tracknumber="0")
    main(["update", str(ipod), str(music)])
    change_tag(music / "Roads.m4a", tracknumber="8/11")
    capsys.readouterr()
    main(["update", str(ipod)])
    output = capsys.readouterr().out
    assert "Track number:\n     1  (empty) → 8\nTrack total:\n     1  (empty) → 11\n" in output


def test_long_lists_are_shortened(ipod: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The first songs are enough to see what is wrong, and --verbose lists them all."""
    add_tracks(ipod, [{"title": f"Song {number}"} for number in range(11)], "More")
    main(["update", str(ipod)])
    output = capsys.readouterr().out
    assert "Song 8\n  and 2 more (--verbose lists them)\nGive the folder" in output
    main(["update", str(ipod), "--verbose"])
    assert "Song 10\nGive the folder" in capsys.readouterr().out


def test_same_changes_are_grouped(
    ipod: Path, music: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The most common change comes first. Only --verbose says which songs have it."""
    main(["add", str(ipod), make_song(music, "Jóga"), make_song(music, "Hunter")])
    capsys.readouterr()
    command = ["update", str(ipod), str(music), "--map", YEAR_FIRST, "--dry-run"]
    main(command)
    output = capsys.readouterr().out
    grouped = "Album:\n     2  Homogenic → 1997: Homogenic\n     1  Dummy → 1994: Dummy\n"
    assert grouped in output
    assert "Hunter" not in output
    main([*command, "--verbose"])
    output = capsys.readouterr().out
    assert grouped in output
    assert "  Björk - Homogenic - Hunter\n    Album: Homogenic → 1997: Homogenic\n" in output


def test_updating_one_album(ipod: Path, music: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """It's normal that the rest of the iPod has no file, so those songs are only counted."""
    add_tracks(ipod, [{"title": "Hunter"}, {"title": "Jóga"}], "More")
    command = ["update", str(ipod), str(music), "--map", "genre=New", "--dry-run"]
    main(command)
    output = capsys.readouterr().out
    assert "     2  music file not found\n" in output
    assert output.endswith("--verbose lists every song.\nNothing was changed.\n")
    assert "Hunter" not in output
    main([*command, "--verbose"])
    assert "Hunter\n  Unknown artist - Unknown album - Jóga\n" in capsys.readouterr().out


def test_unclear_songs(ipod: Path, music: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """They are named, and stay the same."""
    shutil.copy(music / "Roads.m4a", music / "other.m4a")
    change_tag(music / "other.m4a", date="2014")
    before = files_in(ipod)
    assert main(["update", str(ipod), str(music), "--map", "genre=New"]) == 0
    assert "music file matches:\n  Portishead - Dummy" in capsys.readouterr().out
    assert files_in(ipod) == before


def test_artist_stays_together(ipod: Path, music: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The iPod lists an artist twice if the songs have different sort artists."""
    unknown = {"title": "Glory Box", "artist": "Portishead", "sort_artist": "?", "genre": "?"}
    other_artist = {"title": "Hunter", "artist": "Björk", "sort_artist": "?"}
    add_tracks(ipod, [unknown, other_artist], "More")
    command = ["update", str(ipod), str(music), "--map", "sort artist=$upper(%artist%)"]
    before = snapshot(ipod)
    change = "     1  ? → PORTISHEAD\n"
    main([*command, "--dry-run"])
    output = capsys.readouterr().out
    assert "Would update 2 of 3 tracks:\n" in output
    assert NEW_SORT_ARTIST in output
    assert change in output
    # "Glory Box" is already counted as a song with a new sort artist.
    assert "     1  music file not found\n" in output
    assert snapshot(ipod) == before
    main(command)
    output = capsys.readouterr().out
    assert "Updated 2 of 3 tracks:\n" in output
    assert change in output
    after = snapshot(ipod).tracks
    changed = {
        track["title"]: {name for name in track if track[name] != before.tracks[track_id][name]}
        for track_id, track in after.items()
        if track["mediatype"] != 4
    }
    assert changed == {"Roads": {"sort_artist"}, "Glory Box": {"sort_artist"}, "Hunter": set()}


def test_songs_with_a_new_sort_artist_are_still_explained(
    ipod: Path, music: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Their other tags stay the same, so the user has to know that gonk needs their file."""
    details = {"artist": "Portishead", "sort_artist": "?", "tracklen": 200_000}
    songs = [{"title": "Glory Box", **details}, {"title": "Numb", **details}]
    add_tracks(ipod, songs, "More")
    for name, date in [("1", "1994"), ("2", "2014")]:
        path = make_song(music, name, artist="Portishead", date=date)
        change_tag(path, title="Glory Box", album="")
    main(["update", str(ipod), str(music), "--verbose"])
    output = capsys.readouterr().out
    assert "Updated 2 of 3 tracks:\n     2  only the sort artist" in output
    assert "file matches:\n  Portishead - Unknown album - Glory Box\n" in output
    assert "not found:\n  Portishead - Unknown album - Numb\nGive the folder" in output


def test_artist_that_was_split_before(
    ipod: Path, music: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """It's put back together even if the songs with a music file already have the right tags."""
    add_tracks(ipod, [{"title": "Glory Box", "artist": "Portishead", "sort_artist": "?"}], "More")
    main(["update", str(ipod), str(music)])
    output = capsys.readouterr().out
    assert output.startswith(f"Updated 1 of 2 tracks:\n{NEW_SORT_ARTIST}")
    assert "Sort artist:\n     1  ? → (empty)\n" in output
    assert "To undo this" in output


def sort_artist_after_update(ipod: Path, music: Path, script: str, **tags: Any) -> str:
    """Add a song without a music file, update the others, and return its sort artist."""
    add_tracks(ipod, [{"title": "Glory Box", "artist": "Portishead", **tags}], "More")
    update_songs(ipod, [str(music)], TagMapping({"sort artist": script}))
    with Database.open(ipod) as db:
        [song] = [track for track in db.tracks() if track.title == "Glory Box"]
    return song.sort_artist


@pytest.mark.parametrize("artist", ["", "?"])
def test_songs_without_an_artist_are_not_related(ipod: Path, music: Path, artist: str) -> None:
    """They can be by anyone, so they don't get each other's sort artist."""
    rename_song(ipod, artist=artist)
    change_tag(music / "Roads.m4a", artist=artist)
    assert sort_artist_after_update(ipod, music, "New", artist=artist, sort_artist="Old") == "Old"


def test_compilations_do_not_decide_the_sort_artist(ipod: Path, music: Path) -> None:
    """Their sort artist can be "Various Artists", which doesn't suit the artist's own albums."""
    mapping = TagMapping({"sort artist": "Various", "compilation": "1"})
    add_tracks(ipod, [{"title": "Glory Box", "artist": "Portishead", "sort_artist": "P"}], "More")
    assert update_songs(ipod, [str(music)], mapping).songs_with_new_sort_artist == []


def test_compilations_keep_their_sort_artist(ipod: Path, music: Path) -> None:
    """A song on a compilation stays with the rest of it, not with the artist's own albums."""
    tags = {"artist": "Portishead", "sort_artist": "Various", "compilation": True}
    assert sort_artist_after_update(ipod, music, "New", **tags) == "Various"


def test_artist_with_other_capital_letters(ipod: Path, music: Path) -> None:
    """The case and spaces of a name can be corrected in the files of only some songs."""
    tags = {"artist": "portishead ", "sort_artist": "?"}
    assert sort_artist_after_update(ipod, music, "New", **tags) == "New"


def test_artist_with_several_sort_artists(ipod: Path, music: Path) -> None:
    """gonk doesn't guess which one is right for a song without a music file."""
    add_tracks(ipod, [{"title": "Glory Box", "artist": "Portishead", "sort_artist": "?"}], "More")
    main(["add", str(ipod), make_song(music, "Numb", artist="Portishead")])
    mapping = TagMapping({"sort artist": "%title%"})
    result = update_songs(ipod, [str(music)], mapping)
    assert len(result.songs) == 2
    assert result.songs_with_new_sort_artist == []


def test_songs_that_changed_meanwhile(
    ipod: Path, music: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another program can change the iPod while gonk reads thousands of files."""

    def match_slowly(*args: Any) -> Any:
        """Let another program change the song's tags after matching."""
        result = match_songs(*args)
        rename_song(ipod, title="X")
        return result

    monkeypatch.setattr(update, "match_songs", match_slowly)
    with pytest.raises(UpdateError, match="changed in the meantime"):
        update_songs(ipod, [str(music)], TagMapping({"album": "New"}))
    assert albums_in(ipod) == {"X": "Dummy"}


def test_failed_change_keeps_the_matches(
    ipod: Path, music: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Which file a song came from is right, whether or not its tags could be changed."""

    def fail(*_: Any, **__: Any) -> None:
        """Fail as if the change were refused."""
        raise EditError("broken")

    monkeypatch.setattr(update, "edit_database", fail)
    with pytest.raises(EditError):
        update_songs(ipod, [str(music)], TagMapping({"album": "New"}))
    [source] = read_record(IDS).sources.values()
    assert source.path == str(music / "Roads.m4a")


@pytest.mark.parametrize("has_id", [True, False])
def test_unusable_record(
    ipod: Path, music: Path, data_home: Path, capsys: pytest.CaptureFixture[str], has_id: bool
) -> None:
    """The songs are matched by their tags instead, and a damaged record is left alone."""
    record_file = data_home / "gonk/ipods/0x000A27.json"
    record_file.parent.mkdir(parents=True)
    record_file.write_text("damaged")
    if not has_id:
        (ipod / "iPod_Control/Device/SysInfo").write_text("ModelNumStr: M9800\n")
    assert main(["update", str(ipod), str(music), "--map", "genre=New"]) == 0
    output = capsys.readouterr().out
    assert "gonk can't use its record of source files: " in output
    assert "Trip Hop → New" in output
    assert record_file.read_text() == "damaged"


def test_recorded_mapping_with_a_mistake(
    ipod: Path, music: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A newer version of gonk may have functions that this one doesn't."""
    record = SourceRecord(mappings=[{"album": "$new()"}, {"unknown": ""}, PLAIN.scripts])
    monkeypatch.setattr(update, "read_record", lambda _: record)
    update_songs(ipod, [str(music)], TagMapping({"album": "New"}))
    assert albums_in(ipod) == {"Roads": "New"}


def test_playlist_files_that_are_not_kept(
    ipod: Path, music: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """As with the other commands, gonk says which on-the-go playlists only the backup has."""
    (ipod / ITUNES / "OTGPlaylistInfo_1").write_bytes(playlist_file(0))
    main(["update", str(ipod), str(music), "--map", "genre=New"])
    assert "aren't kept on the iPod: OTGPlaylistInfo_1." in capsys.readouterr().out


def test_progress(
    ipod: Path, music: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Reading thousands of files takes long, so a terminal shows a counter."""
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True)
    make_song(music, "Hunter")
    main(["update", str(ipod), str(music)])
    assert capsys.readouterr().err == "Read 1 of 2 files\rRead 2 of 2 files\n"


def test_errors_are_printed(ipod: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A folder that doesn't exist, or a mistake in a script, ends in a message."""
    assert main(["update", str(ipod), str(tmp_path / "missing")]) == 1
    assert "no such file or folder" in capsys.readouterr().err
    assert main(["update", str(ipod), "--old-map", "album=$nope("]) == 1
    assert "Mistake in the script for album" in capsys.readouterr().err
