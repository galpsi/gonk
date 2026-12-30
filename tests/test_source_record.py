import errno
import os
from pathlib import Path
from typing import Any

import pytest
from audio_files import make_mp3
from helpers import snapshot
from mutagen.easyid3 import EasyID3

from gonk import add, edit, ipod_files, source_record
from gonk.cli import main
from gonk.device import read_ipod_ids
from gonk.edit import EditError
from gonk.mapping import TagMapping
from gonk.source_record import (
    RecordError,
    Source,
    SourceRecord,
    forget_sources,
    read_record,
    remember_sources,
)

IDS = ["0x000A27"]
PLAIN = TagMapping({})
YEAR_FIRST = TagMapping({"album": "[$year(%date%): ]%album%"})


@pytest.fixture
def ipod(fake_ipod: Path) -> Path:
    """An empty iPod with an ID."""
    set_ids(fake_ipod, "FirewireGuid: 0x000A27\n")
    return fake_ipod


@pytest.fixture
def record_file(data_home: Path) -> Path:
    """Where the iPod's record goes. It doesn't exist yet."""
    return data_home / "gonk/ipods/0x000A27.json"


def set_ids(mountpoint: Path, ids: str) -> None:
    """Change the IDs that an iPod gives."""
    (mountpoint / "iPod_Control/Device/SysInfo").write_text(f"ModelNumStr: M9800\n{ids}")


def make_song(folder: Path, title: str) -> Path:
    """Create an MP3 file with a title."""
    path = make_mp3(folder / f"{title}.mp3")
    tags = EasyID3()
    tags.update({"title": title, "artist": "Björk", "album": "Homogenic"})
    tags.save(path)
    return path


def titles_by_source(mountpoint: Path) -> dict[str, str]:
    """Return the title that the iPod has for each recorded source file."""
    tracks = snapshot(mountpoint).tracks
    record = read_record(read_ipod_ids(mountpoint))
    return {source.path: tracks[track_id]["title"] for track_id, source in record.sources.items()}


def test_nothing_is_recorded_yet() -> None:
    """An iPod that gonk hasn't changed has an empty record."""
    assert read_record(IDS) == SourceRecord({}, [])


def test_songs_are_added_to_the_record() -> None:
    """Earlier songs and mappings are kept, and a mapping is only listed once."""
    remember_sources(
        IDS, {1: Source("/music/a.flac", 1000), 2: Source("/music/b.flac", 1000)}, [PLAIN]
    )
    remember_sources(
        IDS, {2: Source("/new/b.flac", 1000), 3: Source("/music/c.flac", 1000)}, [YEAR_FIRST]
    )
    remember_sources(IDS, {}, [PLAIN])
    assert read_record(IDS) == SourceRecord(
        {
            1: Source("/music/a.flac", 1000),
            2: Source("/new/b.flac", 1000),
            3: Source("/music/c.flac", 1000),
        },
        [PLAIN.scripts, YEAR_FIRST.scripts],
    )


def test_mapping_can_be_used_again() -> None:
    """Every field's script is recorded, so a new default in gonk doesn't change an old mapping."""
    remember_sources(IDS, {}, [YEAR_FIRST])
    [scripts] = read_record(IDS).mappings
    assert scripts["album"] == "[$year(%date%): ]%album%"
    assert scripts["title"] == "%title%"
    assert TagMapping(scripts).scripts == YEAR_FIRST.scripts


def test_file_name_that_is_not_text() -> None:
    """Linux file names can have bytes that aren't text, and they still have to be found."""
    source = os.fsdecode(b"/music/J\xf3ga.mp3")
    remember_sources(IDS, {1: Source(source, 1000)}, [PLAIN])
    assert read_record(IDS).sources == {1: Source(source, 1000)}


def test_every_ipod_has_its_own_record() -> None:
    """IDs of songs are only unique on one iPod."""
    remember_sources(IDS, {1: Source("/music/a.flac", 1000)}, [PLAIN])
    assert read_record(["0x000A28"]) == SourceRecord({}, [])


def test_ipod_that_gets_a_better_id() -> None:
    """A record under another ID of the same iPod still counts, but the best ID has the newest."""
    remember_sources(
        ["JQ1"], {1: Source("/music/a.flac", 1000), 2: Source("/music/b.flac", 1000)}, [PLAIN]
    )
    remember_sources(["0x000A27", "JQ1"], {2: Source("/new/b.flac", 1000)}, [YEAR_FIRST])
    assert read_record(["0x000A27", "JQ1"]) == SourceRecord(
        {1: Source("/music/a.flac", 1000), 2: Source("/new/b.flac", 1000)},
        [PLAIN.scripts, YEAR_FIRST.scripts],
    )
    remember_sources(["JQ1"], {2: Source("/old/b.flac", 1000)}, [PLAIN])
    assert read_record(["0x000A27", "JQ1"]).sources[2].path == "/new/b.flac"


def test_folder_that_is_a_link(tmp_path: Path) -> None:
    """After a link, ".." is the parent of the folder that the link leads to."""
    song = tmp_path / "real/song.mp3"
    (tmp_path / "real/sub").mkdir(parents=True)
    song.touch()
    (tmp_path / "link").symlink_to("real/sub")
    remember_sources(IDS, {1: Source(f"{tmp_path}/link/../song.mp3", 1000)}, [PLAIN])
    assert Path(read_record(IDS).sources[1].path).samefile(song)


def test_forget() -> None:
    """Only the given songs are dropped, and songs that aren't recorded don't matter."""
    remember_sources(
        IDS, {1: Source("/music/a.flac", 1000), 2: Source("/music/b.flac", 1000)}, [PLAIN]
    )
    forget_sources(IDS, [2, 3])
    assert read_record(IDS) == SourceRecord({1: Source("/music/a.flac", 1000)}, [PLAIN.scripts])


@pytest.mark.parametrize(
    "contents",
    [
        "",
        "{",
        "[]",
        "{}",
        '{"sources": [], "mappings": []}',
        '{"sources": {"a": ""}}',
        "\udcff",
        '{"sources": {"1": "/a.mp3"}, "mappings": []}',
    ],
)
def test_damaged_record(record_file: Path, contents: str) -> None:
    """A damaged record is reported and left alone, because it may still be repaired by hand."""
    record_file.parent.mkdir(parents=True)
    record_file.write_bytes(contents.encode(errors="surrogateescape"))
    before = record_file.read_bytes()
    with pytest.raises(RecordError, match="can't be read"):
        remember_sources(IDS, {1: Source("/music/a.flac", 1000)}, [PLAIN])
    assert record_file.read_bytes() == before


def test_failed_save(record_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """If the disk fills up, the old record is still there."""
    remember_sources(IDS, {1: Source("/music/a.flac", 1000)}, [PLAIN])
    before = record_file.read_bytes()

    def fill_disk(path: Path, data: bytes) -> None:
        """Write half of the file, then fail."""
        path.write_bytes(data[: len(data) // 2])
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(source_record, "write_checked", fill_disk)
    with pytest.raises(RecordError, match="No space left"):
        remember_sources(IDS, {2: Source("/music/b.flac", 1000)}, [PLAIN])
    assert record_file.read_bytes() == before


def test_add_records_songs(
    ipod: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The record has the whole path of each song's source file, and the mapping that was used."""
    songs = [make_song(tmp_path, "Jóga"), make_song(tmp_path, "Hunter")]
    monkeypatch.chdir(tmp_path)
    assert main(["add", str(ipod), "Jóga.mp3", "Hunter.mp3", "--map", "genre=Pop"]) == 0
    assert "couldn't remember" not in capsys.readouterr().out
    assert titles_by_source(ipod) == {str(path): path.stem for path in songs}
    assert read_record(IDS).mappings == [TagMapping({"genre": "Pop"}).scripts]


def test_add_only_records_what_it_did(
    ipod: Path, tmp_path: Path, data_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A dry run or a failed change records nothing."""
    song = str(make_song(tmp_path, "Jóga"))
    add.add_music(ipod, [song], PLAIN, dry_run=True)

    def fail_for_real(*_: Any, dry_run: bool = False) -> None:
        """Let only the check before the change succeed."""
        if not dry_run:
            raise EditError("broken")

    monkeypatch.setattr(add, "edit_database", fail_for_real)
    with pytest.raises(EditError):
        add.add_music(ipod, [song], PLAIN)
    assert not (data_home / "gonk/ipods").exists()


def test_late_failure(ipod: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """If the iPod is unplugged after it got the song, the song is still recorded."""
    song = str(make_song(tmp_path, "Jóga"))
    unplugged = tmp_path / "unplugged"

    def install_and_unplug(*args: Any) -> None:
        """Change the iPod, then make it disappear."""
        ipod_files.replace_database_files(*args)
        ipod.rename(unplugged)
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(edit, "replace_database_files", install_and_unplug)
    with pytest.raises(EditError, match="may already have the change"):
        add.add_music(ipod, [song], PLAIN)
    assert titles_by_source(unplugged) == {song: "Jóga"}
    assert read_record(IDS).mappings == [PLAIN.scripts]


def test_add_without_a_record(
    ipod: Path, tmp_path: Path, data_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """If the record can't be saved, the song is still added, and gonk says so."""
    set_ids(ipod, "")
    assert main(["add", str(ipod), str(make_song(tmp_path, "Jóga"))]) == 0
    output = capsys.readouterr().out
    assert output.startswith("Added 1 track:")
    assert "couldn't remember the source files: The iPod doesn't say which one it is." in output
    assert [track["title"] for track in snapshot(ipod).tracks.values()] == ["Jóga"]
    assert not (data_home / "gonk/ipods").exists()


def test_rm_forgets_songs(ipod: Path, tmp_path: Path) -> None:
    """Removed songs leave the record, but a dry run changes nothing."""
    songs = [str(make_song(tmp_path, title)) for title in ("Jóga", "Hunter")]
    main(["add", str(ipod), *songs])
    command = ["rm", str(ipod), "--title", "Hunter", "--yes"]
    main([*command, "--dry-run"])
    assert len(read_record(IDS).sources) == 2
    assert main(command) == 0
    assert titles_by_source(ipod) == {songs[0]: "Jóga"}


def test_rm_with_a_damaged_record(ipod: Path, tmp_path: Path, record_file: Path) -> None:
    """The record isn't needed to remove a song."""
    main(["add", str(ipod), str(make_song(tmp_path, "Jóga"))])
    record_file.write_text("damaged")
    assert main(["rm", str(ipod), "--title", "Jóga", "--yes"]) == 0
    assert not snapshot(ipod).tracks
    assert record_file.read_text() == "damaged"
