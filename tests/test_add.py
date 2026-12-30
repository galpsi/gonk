import errno
import os
import random
import shutil
from collections import namedtuple
from pathlib import Path
from typing import Any

import pytest
from audio_files import make_m4a, make_mp3
from conftest import add_tracks
from helpers import ITUNES, files_in, playlist_file, snapshot
from mutagen.easyid3 import EasyID3
from mutagen.easymp4 import EasyMP4

from gonk.add import Added, AddError, add_music
from gonk.backup import list_backups
from gonk.cli import main
from gonk.edit import EditError, edit_database
from gonk.gpod import DatabaseError
from gonk.ipod_files import write_checked
from gonk.mapping import TagMapping

MUSIC = "iPod_Control/Music"
PLAIN = TagMapping({})


@pytest.fixture
def ipod(fake_ipod: Path) -> Path:
    """An iPod that already has one song, in a playlist."""
    song = {"title": "Old", "artist": "Björk", "ipod_path": ":iPod_Control:Music:F00:old.mp3"}
    add_tracks(fake_ipod, [song], "Favourites")
    (fake_ipod / MUSIC / "F00/old.mp3").write_bytes(b"old song")
    return fake_ipod


@pytest.fixture
def mp3(tmp_path: Path) -> Path:
    """An MP3 file with tags."""
    path = make_mp3(tmp_path / "joga.mp3")
    tags = EasyID3()
    tags.update({"title": "Jóga", "artist": "Björk", "album": "Homogenic", "date": "1997-09-22"})
    tags.update({"tracknumber": "2/10", "discnumber": "1/1", "albumartistsort": "Bjork"})
    tags.save(path)
    return path


@pytest.fixture
def m4a(tmp_path: Path) -> Path:
    """An Apple Lossless file with a title."""
    path = make_m4a(tmp_path / "hunter.M4A", seconds=200, codec="alac")
    audio = EasyMP4(path)
    audio["title"] = "Hunter"
    audio.save()
    return path


def music_in(mountpoint: Path) -> list[bytes]:
    """Return the contents of every music file but the one that was there before."""
    return [data for data, _ in files_in(mountpoint / MUSIC).values() if data != b"old song"]


def fail(*_: Any, **__: Any) -> Any:
    """Fail as a broken disk does."""
    raise OSError(errno.EIO, "Input/output error")


def test_adds_songs(ipod: Path, mp3: Path, m4a: Path) -> None:
    """The files are copied, listed in the library, and nothing else changes."""
    before = snapshot(ipod)
    result = add_music(ipod, [str(mp3), str(m4a)], PLAIN)
    after = snapshot(ipod)
    assert result.backup
    assert not result.skipped
    new = after.tracks.keys() - before.tracks.keys()
    assert after.without(frozenset(new)) == before
    assert [new <= set(playlist["members"]) for playlist in after.playlists] == [True, False]
    for source, track in zip((mp3, m4a), result.tracks, strict=True):
        copy = ipod.joinpath(*track.ipod_path.strip(":").split(":"))
        assert copy.read_bytes() == source.read_bytes()
        assert copy.suffix == source.suffix.lower()
    assert len(music_in(ipod)) == 2


def test_fields_of_an_mp3(ipod: Path, mp3: Path) -> None:
    """The iPod gets the mapped tags, and the technical details that foo_dop writes too."""
    add_music(ipod, [str(mp3)], TagMapping({"album": "[$year(%date%): ]%album%"}))
    [track] = [track for track in snapshot(ipod).tracks.values() if track["title"] == "Jóga"]
    expected = {
        "artist": "Björk",
        "album": "1997: Homogenic",
        "sort_albumartist": "Bjork",
        "genre": "",
        "year": 1997,
        "track_nr": 2,
        "tracks": 10,
        "cd_nr": 1,
        "cds": 1,
        "compilation": 0,
        "tracklen": 130,
        "bitrate": 128,
        "samplerate": 44100,
        "samplerate2": 44100.0,
        "size": mp3.stat().st_size,
        "time_modified": int(mp3.stat().st_mtime),
        "filetype": "MPEG audio file",
        "filetype_marker": 0x4D503320,
        "type1": 0,
        "type2": 1,
        "mediatype": 1,
        "has_artwork": 2,
        "visible": 1,
        "unk126": 0xFFFF,
        "unk144": 12,
    }
    assert {name: track[name] for name in expected} == expected
    assert track["time_added"] > 0


def test_fields_of_an_apple_lossless_file(ipod: Path, m4a: Path) -> None:
    """M4A files are marked as such, and named after what is in them."""
    add_music(ipod, [str(m4a)], PLAIN)
    [track] = [track for track in snapshot(ipod).tracks.values() if track["title"] == "Hunter"]
    assert track["filetype"] == "Apple Lossless audio file"
    assert (track["filetype_marker"], track["type1"], track["type2"]) == (0x4D344120, 0, 0)


def test_dry_run_only_reads(ipod: Path, mp3: Path, data_home: Path) -> None:
    """A dry run says what would be added, without writing anywhere."""
    before = files_in(ipod)
    result = add_music(ipod, [str(mp3)], PLAIN, dry_run=True)
    assert [track.title for track in result.tracks] == ["Jóga"]
    assert result.backup is None
    assert files_in(ipod) == before
    assert not data_home.exists()


def test_songs_the_ipod_has_are_skipped(ipod: Path, mp3: Path) -> None:
    """The same song isn't added twice, not even within one command."""
    result = add_music(ipod, [str(mp3), str(mp3)], PLAIN)
    assert (len(result.tracks), result.skipped) == (1, [str(mp3)])
    before = files_in(ipod)
    assert add_music(ipod, [str(mp3)], PLAIN) == Added([], [], [str(mp3)], [], [], None)
    assert files_in(ipod) == before


@pytest.mark.parametrize("script", ["%title% [(%track artist%)]", "$upper(%title%)"])
def test_spaces_at_the_ends_and_case_do_not_matter(ipod: Path, mp3: Path, script: str) -> None:
    """foo_dop's script for titles can leave a space, and Picard can change capital letters."""
    add_music(ipod, [str(mp3)], TagMapping({"title": script}))
    assert add_music(ipod, [str(mp3)], PLAIN).skipped == [str(mp3)]


def test_song_without_its_disc_number_is_skipped(ipod: Path, mp3: Path) -> None:
    """A song on disc 1 is still the same song after its disc number is removed."""
    add_music(ipod, [str(mp3)], PLAIN)
    tags = EasyID3(mp3)
    del tags["discnumber"]
    tags.save(mp3)
    assert add_music(ipod, [str(mp3)], PLAIN).skipped == [str(mp3)]


@pytest.mark.parametrize("tag", ["title", "artist", "album", "discnumber", "tracknumber"])
def test_similar_songs_are_added(ipod: Path, mp3: Path, tag: str) -> None:
    """A song with one other tag is another song."""
    add_music(ipod, [str(mp3)], PLAIN)
    tags = EasyID3(mp3)
    tags[tag] = "7"
    tags.save(mp3)
    assert len(add_music(ipod, [str(mp3)], PLAIN).tracks) == 1


@pytest.mark.parametrize(("seconds", "added"), [(202, 0), (203, 1)])
def test_length_tells_songs_apart(ipod: Path, m4a: Path, seconds: int, added: int) -> None:
    """A live version can have the same tags, but rarely the same length."""
    add_music(ipod, [str(m4a)], PLAIN)
    other = make_m4a(m4a.with_name("other.m4a"), seconds=seconds, codec="alac")
    audio = EasyMP4(other)
    audio["title"] = "Hunter"
    audio.save()
    assert len(add_music(ipod, [str(other)], PLAIN).tracks) == added


def test_one_bad_file_stops_everything(ipod: Path, mp3: Path, tmp_path: Path) -> None:
    """All files are checked before the first one is copied."""
    before = files_in(ipod)
    with pytest.raises(AddError, match=r"missing\.mp3: There is no such file\. Nothing was added"):
        add_music(ipod, [str(mp3), str(tmp_path / "missing.mp3")], PLAIN)
    assert files_in(ipod) == before


def test_full_ipod(ipod: Path, mp3: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Music that doesn't fit is refused before it is copied."""
    before = files_in(ipod)
    disk = namedtuple("disk", "f_frsize f_bavail")
    block = 32768
    # The song is smaller than a block, but takes up a whole one.
    enough = 20_000_000 // block + 2
    monkeypatch.setattr(os, "statvfs", lambda _: disk(block, enough - 1))
    with pytest.raises(AddError, match="has 20 MB free"):
        add_music(ipod, [str(mp3)], PLAIN)
    assert files_in(ipod) == before
    monkeypatch.setattr(os, "statvfs", lambda _: disk(block, enough))
    assert add_music(ipod, [str(mp3)], PLAIN).tracks


def test_other_ipods_get_no_music(ipod: Path, mp3: Path) -> None:
    """A model that gonk can't change is refused before anything is copied."""
    (ipod / "iPod_Control/Device/SysInfo").write_text("ModelNumStr: MA002\n")
    before = files_in(ipod)
    with pytest.raises(EditError, match="can only change"):
        add_music(ipod, [str(mp3)], PLAIN)
    assert files_in(ipod) == before


def test_failed_copy(ipod: Path, mp3: Path, m4a: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """If one file can't be copied, the earlier ones are deleted again."""
    before = files_in(ipod)

    def fail_on_m4a(path: Path, data: bytes) -> None:
        """Write half of the second file."""
        if path.suffix == ".m4a":
            path.write_bytes(data[:10])
            fail()
        write_checked(path, data)

    monkeypatch.setattr("gonk.add.write_checked", fail_on_m4a)
    with pytest.raises(OSError, match="Input/output"):
        add_music(ipod, [str(mp3), str(m4a)], PLAIN)
    assert files_in(ipod) == before


def test_file_that_changes_meanwhile(
    ipod: Path, mp3: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The database would have the wrong size for a file that changed after it was read."""
    before = files_in(ipod)

    def edit_and_change(*args: Any, **options: Any) -> Any:
        """Change the music file after the database was checked."""
        mp3.write_bytes(mp3.read_bytes() + b"more")
        return edit_database(*args, **options)

    monkeypatch.setattr("gonk.add.edit_database", edit_and_change)
    with pytest.raises(AddError, match="changed while"):
        add_music(ipod, [str(mp3)], PLAIN)
    assert files_in(ipod) == before


def test_failure_before_the_database_is_replaced(
    ipod: Path, mp3: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The copied music is deleted again if the database stays the old one."""
    before = files_in(ipod)
    monkeypatch.setattr("gonk.edit.replace_database_files", fail)
    with pytest.raises(OSError, match="Input/output"):
        add_music(ipod, [str(mp3)], PLAIN)
    assert files_in(ipod) == before


def test_failure_after_the_database_was_replaced(
    ipod: Path, mp3: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Music that the database already lists is kept, and the error says how to undo it."""
    monkeypatch.setattr("gonk.ipod_files._delete_temporary", fail)
    with pytest.raises(EditError, match="may already have the change") as error:
        add_music(ipod, [str(mp3)], PLAIN)
    [saved] = list_backups([])
    assert str(error.value).endswith(f"backed up as {saved.name}")
    assert "Jóga" in [track["title"] for track in snapshot(ipod).tracks.values()]
    assert music_in(ipod) == [mp3.read_bytes()]


def test_music_is_kept_if_the_database_cannot_be_read(
    ipod: Path, mp3: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If gonk can't tell whether the database lists a file, it leaves the file alone."""

    def damage(mountpoint: Path, *_: Any) -> None:
        """Replace the database by something else, and fail."""
        (mountpoint / ITUNES / "iTunesDB").write_bytes(b"damaged")
        fail()

    monkeypatch.setattr("gonk.edit.replace_database_files", damage)
    with pytest.raises(OSError, match="Input/output"):
        add_music(ipod, [str(mp3)], PLAIN)
    with pytest.raises(DatabaseError):
        snapshot(ipod)
    assert music_in(ipod) == [mp3.read_bytes()]


def test_music_is_on_the_disk_before_the_database(
    ipod: Path, mp3: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The new folder entries are synced first, in case the iPod is unplugged."""
    steps: list[str] = []

    def record_edit(*args: Any, dry_run: bool = False) -> Any:
        """Note when the database is changed for real."""
        if not dry_run:
            steps.append("database")
        return edit_database(*args, dry_run=dry_run)

    monkeypatch.setattr("gonk.add.sync_folder", lambda folder: steps.append(folder.name))
    monkeypatch.setattr("gonk.add.edit_database", record_edit)
    [track] = add_music(ipod, [str(mp3)], PLAIN).tracks
    assert steps == [track.ipod_path.split(":")[3], "database"]


def test_names_in_use_are_not_chosen(
    ipod: Path, mp3: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A new file never replaces another song, whatever its extension."""
    taken = {"title": "Taken", "ipod_path": ":iPod_Control:Music:F00:gonk000001.m4a"}
    add_tracks(ipod, [taken], "More")
    numbers = iter([1, 2])
    monkeypatch.setattr(random, "choice", lambda folders: folders[0])
    monkeypatch.setattr(random, "randrange", lambda _: next(numbers))
    [track] = add_music(ipod, [str(mp3)], PLAIN).tracks
    assert track.ipod_path == ":iPod_Control:Music:F00:gonk000002.mp3"


def test_unlisted_files_are_left_alone(
    ipod: Path, mp3: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Undoing an earlier add leaves files that the database doesn't list."""
    (ipod / MUSIC / "F00/gonk000001.m4a").write_bytes(b"left behind")
    numbers = iter([1, 2])
    monkeypatch.setattr(random, "choice", lambda folders: folders[0])
    monkeypatch.setattr(random, "randrange", lambda _: next(numbers))
    [track] = add_music(ipod, [str(mp3)], PLAIN).tracks
    assert track.ipod_path == ":iPod_Control:Music:F00:gonk000002.mp3"


def test_file_that_appears_meanwhile(
    ipod: Path, mp3: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file that gonk didn't create is neither replaced nor deleted."""
    other = ipod / MUSIC / "F00/gonk000001.mp3"

    def edit_and_create(*args: Any, **options: Any) -> Any:
        """Create the file after its name was chosen."""
        other.write_bytes(b"other")
        return edit_database(*args, **options)

    monkeypatch.setattr(
        "gonk.add._choose_unused_path", lambda *_: ":iPod_Control:Music:F00:gonk000001"
    )
    monkeypatch.setattr("gonk.add.edit_database", edit_and_create)
    with pytest.raises(FileExistsError):
        add_music(ipod, [str(mp3)], PLAIN)
    assert other.read_bytes() == b"other"


def test_song_without_its_music_file(
    ipod: Path, mp3: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A song that is only listed isn't called "already on the iPod"."""
    [track] = add_music(ipod, [str(mp3)], PLAIN).tracks
    ipod.joinpath(*track.ipod_path.strip(":").split(":")).unlink()
    assert main(["add", str(ipod), str(mp3)]) == 0
    message = f"Listed on the iPod, but its music file is missing: {mp3}\nNothing was changed.\n"
    assert capsys.readouterr().out == message


@pytest.mark.parametrize("date", [-1, 2**31 + 2**27, 2**33])
def test_file_date_that_does_not_fit(ipod: Path, mp3: Path, date: int) -> None:
    """A wrong date on a file doesn't stop it from being added."""
    os.utime(mp3, (date, date))
    add_music(ipod, [str(mp3)], PLAIN)
    [track] = [track for track in snapshot(ipod).tracks.values() if track["title"] == "Jóga"]
    assert track["time_modified"] == 0


def test_file_name_that_is_not_text(ipod: Path, tmp_path: Path) -> None:
    """The title comes from the file name if there is no tag, and Linux allows any bytes there."""
    path = make_mp3(tmp_path / "a\udcff.mp3")
    add_music(ipod, [str(path)], PLAIN)
    assert "a?" in [track["title"] for track in snapshot(ipod).tracks.values()]
    assert add_music(ipod, [str(path)], PLAIN).skipped


def test_text_with_a_zero_byte(ipod: Path, m4a: Path) -> None:
    """The database only keeps the text before it, which must still match the next time."""
    audio = EasyMP4(m4a)
    audio["title"] = "Hunter\0more"
    audio.save()
    add_music(ipod, [str(m4a)], PLAIN)
    assert add_music(ipod, [str(m4a)], PLAIN).skipped


def test_ipod_without_music_folders(ipod: Path, mp3: Path) -> None:
    """gonk doesn't guess where the music goes."""
    shutil.rmtree(ipod / MUSIC)
    with pytest.raises(AddError, match="no music folders"):
        add_music(ipod, [str(mp3)], PLAIN)


def test_command(ipod: Path, mp3: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The command lists what it did, and how to undo it."""
    (ipod / "iPod_Control/Device/SysInfo").write_text(
        "ModelNumStr: M9800\nFirewireGuid: 0x000A27\n"
    )
    command = ["add", str(ipod), str(mp3), "--map", "album=$nope("]
    assert main([*command, "--dry-run"]) == 1
    assert "Mistake in the script for album" in capsys.readouterr().err
    command[-1] = "album=[$year(%date%): ]%album%"
    assert main([*command, "--dry-run"]) == 0
    song = "  Björk - 1997: Homogenic - Jóga\n"
    assert (
        capsys.readouterr().out == f"Would add 1 track, about 1 MB:\n{song}Nothing was changed.\n"
    )
    assert main(command) == 0
    output = capsys.readouterr().out
    assert output.startswith(f"Added 1 track:\n{song}To undo this: gonk restore {ipod} --from ")
    assert main(command) == 0
    assert capsys.readouterr().out == f"Already on the iPod: {mp3}\nNothing was changed.\n"


def test_undo(ipod: Path, mp3: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The printed command brings back the old database."""
    before = snapshot(ipod)
    main(["add", str(ipod), str(mp3)])
    undo = capsys.readouterr().out.split("To undo this: gonk ")[1].splitlines()[0]
    assert main(undo.split()) == 0
    assert snapshot(ipod) == before


def test_errors_are_printed(ipod: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Every kind of failure ends in a message."""
    assert main(["add", str(ipod), str(tmp_path / "missing.mp3")]) == 1
    assert "There is no such file" in capsys.readouterr().err
    (ipod / ITUNES / "iTunesDB").unlink()
    assert main(["add", str(ipod), str(tmp_path / "missing.mp3")]) == 1
    assert capsys.readouterr().err.startswith("gonk: ")


def test_playlist_files_that_are_not_kept(
    ipod: Path, mp3: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """On-the-go playlists after a missing number are named, as they only stay in the backup."""
    playlist = playlist_file(0)
    for name in ("", "_1", "_3"):
        (ipod / ITUNES / f"OTGPlaylistInfo{name}").write_bytes(playlist)
    assert main(["add", str(ipod), str(mp3)]) == 0
    assert "aren't kept on the iPod: OTGPlaylistInfo_3. " in capsys.readouterr().out
    assert len(snapshot(ipod).playlists) == 4


def test_empty_playlist_file(
    ipod: Path, mp3: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The file that a cleared playlist leaves doesn't get in the way, not even after a failure."""
    (ipod / ITUNES / "OTGPlaylistInfo").touch()
    (ipod / ITUNES / "OTGPlaylistInfo_2").touch()
    before = files_in(ipod)
    with monkeypatch.context() as patch:
        patch.setattr("gonk.edit.replace_database_files", fail)
        assert main(["add", str(ipod), str(mp3)]) == 1
    assert files_in(ipod) == before
    capsys.readouterr()
    assert main(["add", str(ipod), str(mp3)]) == 0
    output = capsys.readouterr().out
    assert "Added 1 track" in output
    assert "On-the-go" not in output
    [saved] = [saved for saved in list_backups([]) if saved.checksums.keys() > {"iTunesDB"}][:1]
    assert (saved.folder / "OTGPlaylistInfo").read_bytes() == b""


def test_saved_playlist_after_an_empty_file(
    ipod: Path, mp3: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The saved playlist becomes a normal one, because its file is removed."""
    playlist = playlist_file(0)
    (ipod / ITUNES / "OTGPlaylistInfo").touch()
    (ipod / ITUNES / "OTGPlaylistInfo_1").write_bytes(playlist)
    assert main(["add", str(ipod), str(mp3)]) == 0
    assert "On-the-go" not in capsys.readouterr().out
    assert [len(saved["members"]) for saved in snapshot(ipod).playlists] == [2, 1, 1]
    assert not (ipod / ITUNES / "OTGPlaylistInfo_1").exists()


@pytest.mark.parametrize("scripts", [{}, {"artist": "%artist%", "album": "%album%"}])
def test_songs_without_tags(ipod: Path, tmp_path: Path, scripts: dict[str, str]) -> None:
    """Files with the same name and no tags are only the same song if their size matches too."""
    paths = [tmp_path / folder / "01.mp3" for folder in ("a", "b", "c")]
    for path in paths:
        path.parent.mkdir()
        make_mp3(path)
    paths[1].write_bytes(paths[1].read_bytes() * 2)
    result = add_music(ipod, [str(path) for path in paths], TagMapping(scripts))
    assert (len(result.tracks), result.skipped) == (2, [str(paths[2])])


def test_other_encoding_of_a_song(ipod: Path, mp3: Path) -> None:
    """With tags, the size doesn't matter: a song can be encoded again."""
    add_music(ipod, [str(mp3)], PLAIN)
    mp3.write_bytes(mp3.read_bytes() + bytes(500))
    assert add_music(ipod, [str(mp3)], PLAIN).skipped


def test_file_that_cannot_be_deleted(
    ipod: Path, mp3: Path, m4a: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After a failure, the other copied files are still deleted."""
    unlink = Path.unlink

    def fail_on_mp3(path: Path, missing_ok: bool = False) -> None:
        """Refuse to delete the first copied file."""
        if path.suffix == ".mp3":
            fail()
        unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr("gonk.edit.replace_database_files", fail)
    monkeypatch.setattr(Path, "unlink", fail_on_mp3)
    with pytest.raises(OSError, match="Input/output"):
        add_music(ipod, [str(mp3), str(m4a)], PLAIN)
    assert music_in(ipod) == [mp3.read_bytes()]
