"""Adding files that have to be converted first."""

import os
import sys
from collections import namedtuple
from pathlib import Path
from typing import Any

import pytest
from audio_files import make_mp3, make_noise
from helpers import files_in, snapshot
from mutagen.flac import FLAC
from mutagen.mp4 import MP4

from gonk import add, convert
from gonk.add import AddError, add_music
from gonk.audio import AudioFormat, read_audio
from gonk.cli import main
from gonk.convert import Conversion, ConvertError
from gonk.gpod import Database, Track
from gonk.mapping import TagMapping
from gonk.source_record import Source, read_record

MUSIC = "iPod_Control/Music"
MAPPING = TagMapping({"album": "[$year(%date%): ]%album%"})


@pytest.fixture
def flac(tmp_path: Path) -> Path:
    """A FLAC file with tags."""
    path = make_noise(tmp_path / "joga.flac", "-ac", "2", seconds=2)
    audio = FLAC(path)
    audio.update({"title": "Jóga", "artist": "Björk", "album": "Homogenic", "date": "1997-09-22"})
    audio.update({"tracknumber": "2", "tracktotal": "10"})
    audio.save()
    return path


def only_track(ipod: Path) -> Track:
    """Return the one track on an iPod."""
    with Database.open(ipod) as db:
        [track] = db.tracks()
    return track


def only_file(ipod: Path) -> Path:
    """Return the one music file on an iPod."""
    [path] = files_in(ipod / MUSIC)
    return path


def test_flac(fake_ipod: Path, flac: Path, cache_folder: Path) -> None:
    """The iPod gets an AAC file, with the tags of the original."""
    before = flac.read_bytes()
    result = add_music(fake_ipod, [str(flac)], MAPPING)
    track, path = only_track(fake_ipod), only_file(fake_ipod)
    assert (track.title, track.artist, track.album) == ("Jóga", "Björk", "1997: Homogenic")
    assert (track.track_number, track.track_total) == (2, 10)
    audio = read_audio(path)
    assert (path.suffix, audio.format) == (".m4a", AudioFormat.AAC)
    # The database has the details of the new file, not of the original or the estimate.
    assert (track.length_ms, track.bitrate_kbps) == (audio.length_ms, audio.bitrate_kbps)
    assert track.size_bytes == path.stat().st_size
    assert result.converted == result.tracks
    assert result.tracks[0].modified == int(flac.stat().st_mtime)
    assert flac.read_bytes() == before
    assert list(cache_folder.iterdir()) == []


def test_original_is_recorded(fake_ipod: Path, flac: Path) -> None:
    """gonk remembers the length of the original file, not that of the converted one."""
    (fake_ipod / "iPod_Control/Device/SysInfo").write_text(
        "ModelNumStr: M9800\nFirewireGuid: 0x1\n"
    )
    audio = FLAC(flac)
    result = add_music(fake_ipod, [str(flac)], MAPPING)
    original_ms = round(audio.info.length * 1000)
    assert result.tracks[0].length_ms != original_ms
    assert list(read_record(["0x1"]).sources.values()) == [Source(str(flac), original_ms)]


def test_temporary_folder(cache_folder: Path) -> None:
    """Converted files don't go to /tmp, which can be too small."""
    with add._create_temporary_folder() as folder:
        assert Path(folder).parent == cache_folder
    assert not Path(folder).exists()


def test_only_some_are_converted(fake_ipod: Path, flac: Path, tmp_path: Path) -> None:
    """MP3 files are copied as they are."""
    mp3 = make_mp3(tmp_path / "a.mp3")
    result = add_music(fake_ipod, [str(mp3), str(flac)], MAPPING)
    assert [track.title for track in result.tracks] == ["a", "Jóga"]
    assert [track.title for track in result.converted] == ["Jóga"]
    assert mp3.read_bytes() in [data for data, _ in files_in(fake_ipod / MUSIC).values()]


def test_second_time(fake_ipod: Path, flac: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A song that the iPod has is skipped before it is converted."""
    add_music(fake_ipod, [str(flac)], MAPPING)
    monkeypatch.setattr(add, "convert_files", None)
    assert add_music(fake_ipod, [str(flac)], MAPPING).skipped == [str(flac)]


def test_dry_run(
    fake_ipod: Path, flac: Path, cache_folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A dry run changes nothing, and doesn't take the time to convert."""
    monkeypatch.setattr(add, "convert_files", None)
    before = files_in(fake_ipod)
    result = add_music(fake_ipod, [str(flac)], MAPPING, dry_run=True)
    assert [track.title for track in result.converted] == ["Jóga"]
    assert files_in(fake_ipod) == before
    assert not cache_folder.exists()


def test_songs_without_tags(fake_ipod: Path, tmp_path: Path) -> None:
    """Different songs can have the same file name and length, so both are added."""
    sources = []
    for name, volume in (("a", 1), ("b", 0.5)):
        (tmp_path / name).mkdir()
        source = make_noise(tmp_path / name / "01.flac", "-af", f"volume={volume}")
        sources.append(str(source))
    result = add_music(fake_ipod, [*sources, sources[0]], MAPPING)
    assert len(result.tracks) == 2
    assert result.skipped == [sources[0]]


def test_ipod_that_changes_meanwhile(
    fake_ipod: Path, flac: Path, cache_folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another program could have added the same songs during a long conversion."""

    def add_while_converting(*args: Any) -> dict[str, Path]:
        """Let another gonk add the song before this one is ready."""
        monkeypatch.undo()
        monkeypatch.setenv("XDG_CACHE_HOME", str(cache_folder.parent))
        monkeypatch.setenv("XDG_DATA_HOME", str(cache_folder.parent / "data"))
        add_music(fake_ipod, [str(flac)], MAPPING)
        return convert.convert_files(*args)

    monkeypatch.setattr(add, "convert_files", add_while_converting)
    with pytest.raises(AddError, match="changed while gonk was converting"):
        add_music(fake_ipod, [str(flac)], MAPPING)
    # The other one's song is still there, and nothing else is.
    assert only_track(fake_ipod).title == "Jóga"
    assert only_file(fake_ipod)


def test_full_computer(
    fake_ipod: Path, flac: Path, cache_folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The converted files have to fit on the computer first."""
    disk = namedtuple("disk", "f_frsize f_bavail")

    def statvfs(path: Any) -> disk:
        """Report a full disk everywhere but on the iPod."""
        return disk(1000, 1_000_000 if Path(path) == fake_ipod else 5)

    monkeypatch.setattr(os, "statvfs", statvfs)
    monkeypatch.setattr(add, "convert_files", None)
    before = files_in(fake_ipod)
    with pytest.raises(AddError, match=f"{cache_folder} has 0 MB free"):
        add_music(fake_ipod, [str(flac)], MAPPING)
    assert files_in(fake_ipod) == before


def test_damaged_file(fake_ipod: Path, flac: Path, tmp_path: Path, cache_folder: Path) -> None:
    """One damaged file stops everything before the iPod is changed."""
    damaged = make_noise(tmp_path / "damaged.flac", seconds=3)
    damaged.write_bytes(damaged.read_bytes()[:-20_000])
    before = files_in(fake_ipod)
    with pytest.raises(AddError, match=r"damaged\.flac: .* Nothing was added"):
        add_music(fake_ipod, [str(flac), str(damaged)], MAPPING)
    assert files_in(fake_ipod) == before
    assert list(cache_folder.iterdir()) == []


@pytest.mark.parametrize("dry_run", [True, False])
def test_no_ffmpeg(
    fake_ipod: Path, flac: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dry_run: bool
) -> None:
    """ffmpeg is only needed to convert, and a dry run also says that it is missing."""
    monkeypatch.setenv("PATH", str(tmp_path))
    before = files_in(fake_ipod)
    with pytest.raises(ConvertError, match="gonk needs ffmpeg"):
        add_music(fake_ipod, [str(flac)], MAPPING, dry_run=dry_run)
    assert files_in(fake_ipod) == before
    assert add_music(fake_ipod, [str(make_mp3(tmp_path / "a.mp3"))], MAPPING, dry_run=dry_run)


def test_larger_than_expected(
    fake_ipod: Path, flac: Path, monkeypatch: pytest.MonkeyPatch, cache_folder: Path
) -> None:
    """The space is checked again with the real sizes, before anything is copied."""
    monkeypatch.setattr(convert, "LOSSLESS_RATIO", 0)
    disk = namedtuple("disk", "f_frsize f_bavail")
    # There is room for the database, but not for about 300 kB of music.
    monkeypatch.setattr(os, "statvfs", lambda _: disk(10_000, 2_010))
    alac = Conversion(AudioFormat.ALAC)
    before = files_in(fake_ipod)
    assert add_music(fake_ipod, [str(flac)], MAPPING, alac, dry_run=True).tracks
    with pytest.raises(AddError, match="has 20 MB free"):
        add_music(fake_ipod, [str(flac)], MAPPING, alac)
    assert files_in(fake_ipod) == before
    assert list(cache_folder.iterdir()) == []


def test_command(
    fake_ipod: Path, flac: Path, config_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The command uses the config file's format, and says what is converted."""
    config_file.write_text('[conversion]\nformat = "alac"\n')
    song = "  Björk - Homogenic - Jóga (converted to Apple Lossless)\n"
    assert main(["add", str(fake_ipod), str(flac), "--dry-run"]) == 0
    output = capsys.readouterr().out
    assert output == f"Would add 1 track, about 1 MB:\n{song}Nothing was changed.\n"
    assert main(["add", str(fake_ipod), str(flac)]) == 0
    assert f"Added 1 track:\n{song}" in capsys.readouterr().out
    assert MP4(only_file(fake_ipod)).info.codec == "alac"


@pytest.mark.parametrize("is_terminal", [True, False])
def test_progress(
    fake_ipod: Path,
    flac: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    is_terminal: bool,
) -> None:
    """A counter shows that gonk is still busy, but only to someone who is watching."""
    monkeypatch.setattr(sys.stderr, "isatty", lambda: is_terminal)
    other = make_noise(tmp_path / "other.flac")
    assert main(["add", str(fake_ipod), str(flac), str(other)]) == 0
    output = capsys.readouterr()
    counter = "Converted 1 of 2 files\rConverted 2 of 2 files\n"
    assert output.err == (counter if is_terminal else "")
    assert output.out.startswith("Added 2 tracks:\n")


def test_nothing_else_changes(fake_ipod: Path, flac: Path, tmp_path: Path) -> None:
    """Songs that were there before stay the same."""
    add_music(fake_ipod, [str(make_mp3(tmp_path / "old.mp3"))], MAPPING)
    before = snapshot(fake_ipod).tracks
    add_music(fake_ipod, [str(flac)], MAPPING)
    after = snapshot(fake_ipod).tracks
    assert len(after) == 2
    assert before.items() <= after.items()
