import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import add_tracks
from helpers import files_in

from gonk.cli import main


def test_lists_playlists_and_tracks(fake_ipod: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The name, playlists and tracks are printed, with placeholders for missing tags."""
    tracks = [{"title": "Jóga", "artist": "Björk", "album": "Homogenic"}, {}]
    add_tracks(fake_ipod, tracks, "日本盤")
    assert main(["ls", str(fake_ipod)]) == 0
    assert capsys.readouterr().out == (
        "TEST\n"
        "\n"
        "Playlists:\n"
        "  TEST: 2 tracks (whole library)\n"
        "  日本盤: 2 tracks\n"
        "\n"
        "2 tracks:\n"
        "  Unknown artist - Unknown album - Untitled\n"
        "  Björk - Homogenic - Jóga\n"
    )


def test_songs_are_sorted_by_album(fake_ipod: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Albums stay together and in order, even if their songs were added at different times."""
    dummy = {"artist": "Portishead", "album": "Dummy"}
    homogenic = {"artist": "Björk", "album": "Homogenic"}
    tracks = [
        {**dummy, "title": "Roads", "track_nr": 8},
        {**homogenic, "title": "Jóga", "track_nr": 2},
        {**dummy, "title": "Strangers", "track_nr": 3},
        {**homogenic, "title": "Hunter", "track_nr": 1},
    ]
    add_tracks(fake_ipod, tracks, "Favourites")
    assert main(["ls", str(fake_ipod)]) == 0
    assert capsys.readouterr().out.endswith(
        "4 tracks:\n"
        "  Björk - Homogenic - Hunter\n"
        "  Björk - Homogenic - Jóga\n"
        "  Portishead - Dummy - Strangers\n"
        "  Portishead - Dummy - Roads\n"
    )


def test_empty_ipod_has_no_tracks(fake_ipod: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """An empty iPod is listed by name, with a note that it has no tracks."""
    assert main(["ls", str(fake_ipod)]) == 0
    output = capsys.readouterr().out
    assert output.startswith("TEST\n")
    assert output.endswith("\nNo tracks\n")


def test_leaves_the_ipod_unchanged(fake_ipod: Path) -> None:
    """Listing neither adds, removes nor rewrites any file on the iPod."""
    add_tracks(fake_ipod, [{"title": "One"}], "Favourites")
    before = files_in(fake_ipod)
    assert main(["ls", str(fake_ipod)]) == 0
    assert files_in(fake_ipod) == before


def test_missing_database_is_an_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A folder that isn't an iPod gives a one-line message and a failing exit status."""
    assert main(["ls", str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("gonk: There is no iPod at")
    assert captured.err.count("\n") == 1


def test_missing_folder_is_an_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A path that doesn't exist suggests that the iPod isn't connected."""
    missing = tmp_path / "unplugged"
    assert main(["ls", str(missing)]) == 1
    message = f"gonk: There is no folder at {missing}. Is the iPod connected and mounted?\n"
    assert capsys.readouterr().err == message


@pytest.mark.usefixtures("no_libgpod")
def test_missing_libgpod_is_an_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Without libgpod, the message names the package to install."""
    (tmp_path / "iPod_Control/iTunes").mkdir(parents=True)
    assert main(["ls", str(tmp_path)]) == 1
    assert "install libgpod4t64" in capsys.readouterr().err


@pytest.mark.usefixtures("no_libgpod")
def test_help_works_without_libgpod(capsys: pytest.CaptureFixture[str]) -> None:
    """The help doesn't need libgpod and mentions the ls command."""
    assert main([]) == 0
    assert "list an iPod's playlists and tracks" in capsys.readouterr().out


def test_closed_pipe_prints_no_error(fake_ipod: Path) -> None:
    """Piping into a program that stops reading, such as head, doesn't print a traceback."""
    read_end, write_end = os.pipe()
    os.close(read_end)
    command = [sys.executable, "-m", "gonk", "ls", str(fake_ipod)]
    result = subprocess.run(command, stdout=write_end, stderr=subprocess.PIPE, text=True)
    os.close(write_end)
    assert result.stderr == ""


def test_control_characters_are_replaced(
    fake_ipod: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Text from the iPod can't split a line or send commands to the terminal."""
    # U+3000 is a space used in Japanese text, so it must survive.
    track = {"title": "a\nb\x1b[31mc", "artist": "d\x7fe", "album": "日本\u3000盤"}
    add_tracks(fake_ipod, [track], "f\tg")
    assert main(["ls", str(fake_ipod)]) == 0
    output = capsys.readouterr().out
    assert "  d\ufffde - 日本\u3000盤 - a\ufffdb\ufffd[31mc\n" in output
    assert "  f\ufffdg: 1 track\n" in output


def test_terminal_without_unicode(fake_ipod: Path) -> None:
    """Characters the terminal can't show become question marks instead of a crash."""
    add_tracks(fake_ipod, [{"title": "Jóga"}], "Favourites")
    command = [sys.executable, "-m", "gonk", "ls", str(fake_ipod)]
    environment = {**os.environ, "PYTHONIOENCODING": "ascii"}
    result = subprocess.run(command, env=environment, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "J?ga" in result.stdout
