from pathlib import Path

import pytest
from conftest import add_tracks
from test_ls import files_in

from gonk.cli import main
from gonk.gpod import DatabaseError
from gonk.ipod_copy import open_ipod

ITUNES = "iPod_Control/iTunes"
SONG = {"title": "Old", "ipod_path": ":iPod_Control:Music:F00:old.mp3"}


def playlist(position: int) -> bytes:
    """Return an on-the-go playlist file with one track."""
    return b"mhpo" + b"".join(n.to_bytes(4, "little") for n in (20, 4, 1, 0, position))


def names_in(mountpoint: Path) -> list[str]:
    """Return the names of an iPod's playlists."""
    with open_ipod(mountpoint) as db:
        return [playlist.name for playlist in db.playlists()]


def test_empty_file(fake_ipod: Path) -> None:
    """An iPod empties the file when a playlist is cleared. Reading leaves it there."""
    add_tracks(fake_ipod, [SONG], "Favourites")
    (fake_ipod / ITUNES / "OTGPlaylistInfo").touch()
    before = files_in(fake_ipod)
    assert names_in(fake_ipod) == ["TEST", "Favourites"]
    assert files_in(fake_ipod) == before


@pytest.mark.parametrize("name", ["OTGPlaylistInfo", "OTGPlaylistInfo_1"])
def test_damaged_file_is_named(
    fake_ipod: Path, name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """The error doesn't blame the database for a problem in another file."""
    add_tracks(fake_ipod, [SONG], "Favourites")
    (fake_ipod / ITUNES / "OTGPlaylistInfo").write_bytes(playlist(0))
    (fake_ipod / ITUNES / name).write_bytes(b"damaged")
    assert main(["ls", str(fake_ipod)]) == 1
    assert f"The iPod's {name} file is damaged" in capsys.readouterr().err


@pytest.mark.parametrize("empty", ["OTGPlaylistInfo", "OTGPlaylistInfo_1"])
def test_playlists_after_an_empty_file(fake_ipod: Path, empty: str) -> None:
    """Clearing one playlist doesn't hide the saved ones after it."""
    add_tracks(fake_ipod, [SONG], "Favourites")
    for name in ("OTGPlaylistInfo", "OTGPlaylistInfo_1", "OTGPlaylistInfo_2"):
        (fake_ipod / ITUNES / name).write_bytes(b"" if name == empty else playlist(0))
    assert len(names_in(fake_ipod)) == 4


@pytest.mark.parametrize("data", [b"", b"damaged"])
def test_play_counts_that_cannot_be_read(fake_ipod: Path, data: bytes) -> None:
    """libgpod ignores these, so gonk can still list the songs."""
    add_tracks(fake_ipod, [SONG], "Favourites")
    (fake_ipod / ITUNES / "Play Counts").write_bytes(data)
    assert names_in(fake_ipod) == ["TEST", "Favourites"]


def test_files_that_libgpod_does_not_read(fake_ipod: Path) -> None:
    """A file after a missing number can't cause an error, so it isn't checked."""
    add_tracks(fake_ipod, [SONG], "Favourites")
    (fake_ipod / ITUNES / "OTGPlaylistInfo").write_bytes(playlist(0))
    (fake_ipod / ITUNES / "OTGPlaylistInfo_2").write_bytes(b"damaged")
    assert len(names_in(fake_ipod)) == 3


def test_errors_name_the_ipod(fake_ipod: Path) -> None:
    """The user doesn't see the temporary folder that gonk opened instead."""
    (fake_ipod / ITUNES / "OTGPlaylistInfo").touch()
    (fake_ipod / ITUNES / "iTunesDB").write_bytes(b"damaged")
    with pytest.raises(DatabaseError, match=f"at {fake_ipod}"), open_ipod(fake_ipod):
        pass
