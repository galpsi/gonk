from pathlib import Path

import pytest
from audio_files import make_flac
from mutagen.flac import FLAC

from gonk.cli import main


@pytest.fixture
def song(tmp_path: Path) -> Path:
    """A FLAC file with a few tags, one of which has control characters."""
    path = make_flac(tmp_path / "joga.flac")
    audio = FLAC(path)
    audio.update({"TITLE": "Jóga", "ARTIST": "Björk\n\x1b[31m", "ALBUM": "Homogenic"})
    audio.update({"DATE": "1997-09-22", "TRACKNUMBER": "2", "TRACKTOTAL": "10"})
    audio.save()
    return path


def test_shows_every_field(song: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Fields are listed with their text, and empty ones are marked."""
    assert main(["preview", str(song), "--map", "Album=[$year(%date%): ]%album%"]) == 0
    assert capsys.readouterr().out == (
        f"{song}\n"
        "  title:             Jóga\n"
        "  artist:            Björk\ufffd\ufffd[31m\n"
        "  album:             1997: Homogenic\n"
        "  album artist:      (empty)\n"
        "  genre:             (empty)\n"
        "  composer:          (empty)\n"
        "  comment:           (empty)\n"
        "  grouping:          (empty)\n"
        "  sort title:        (empty)\n"
        "  sort artist:       (empty)\n"
        "  sort album:        (empty)\n"
        "  sort album artist: (empty)\n"
        "  sort composer:     (empty)\n"
        "  compilation:       no\n"
        "  year:              1997\n"
        "  track:             2 of 10\n"
        "  disc:              (empty)\n"
    )


def test_shows_compilations_and_unusual_file_names(
    song: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Compilations are marked, and a file name can't send control characters to a terminal."""
    path = song.rename(tmp_path / "jo\nga.flac")
    assert main(["preview", str(path), "--map", "compilation=1"]) == 0
    output = capsys.readouterr().out
    assert output.startswith(f"{tmp_path}/jo\ufffdga.flac\n")
    assert "  compilation:       yes\n" in output


def test_shows_a_total_without_a_number(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The iPod gets the total even if the number is missing or isn't one, such as A3."""
    audio = FLAC(make_flac(tmp_path / "a.flac"))
    audio.update({"TRACKNUMBER": "A3", "TRACKTOTAL": "9", "DISCNUMBER": "2"})
    audio.save()
    assert main(["preview", str(tmp_path / "a.flac")]) == 0
    output = capsys.readouterr().out
    assert "  track:             ? of 9\n" in output
    assert "  disc:              2\n" in output


def test_unreadable_file_does_not_stop_the_others(
    song: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The readable files are shown, and the exit status reports the failure."""
    missing = tmp_path / "mis\nsing.mp3"
    assert main(["preview", str(missing), str(song)]) == 1
    captured = capsys.readouterr()
    assert "Jóga" in captured.out
    assert captured.err == f"gonk: {tmp_path}/mis\ufffdsing.mp3: There is no such file\n"


def test_mistake_in_a_script(song: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Nothing is shown if a script is broken."""
    assert main(["preview", str(song), "--map", "album=$shout(a)"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "script for album: Unknown function $shout" in captured.err


def test_map_without_a_script(song: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """--map explains the form it needs."""
    with pytest.raises(SystemExit):
        main(["preview", str(song), "--map", "album"])
    assert "should look like FIELD=SCRIPT" in capsys.readouterr().err


@pytest.mark.usefixtures("no_libgpod")
def test_leaves_the_file_unchanged_without_libgpod(song: Path) -> None:
    """Previewing only reads the file, and needs no iPod library."""
    before = (song.read_bytes(), song.stat().st_mtime_ns)
    assert main(["preview", str(song)]) == 0
    assert (song.read_bytes(), song.stat().st_mtime_ns) == before
