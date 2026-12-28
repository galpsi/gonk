"""A fake iPod in a temp dir. Tests must never touch a real one."""

import os
from collections.abc import Iterator
from ctypes import CDLL, POINTER, c_char_p, c_int, c_int32
from pathlib import Path
from typing import Any

import pytest

from gonk.gpod import _lib
from gonk.gpod._lib import load
from gonk.gpod.structs import GError, Itdb_iTunesDB, Itdb_Playlist, Itdb_Track

MINI_2G_MODEL = b"M9800"


def writing_functions() -> tuple[CDLL, CDLL]:
    """Declare the write functions only the tests need."""
    gpod, glib = load()
    gpod.itdb_init_ipod.argtypes = [c_char_p, c_char_p, c_char_p, POINTER(POINTER(GError))]
    gpod.itdb_init_ipod.restype = c_int
    gpod.itdb_playlist_new.argtypes = [c_char_p, c_int]
    gpod.itdb_playlist_new.restype = POINTER(Itdb_Playlist)
    gpod.itdb_playlist_add.argtypes = [POINTER(Itdb_iTunesDB), POINTER(Itdb_Playlist), c_int32]
    gpod.itdb_playlist_add.restype = None
    gpod.itdb_playlist_remove_track.argtypes = [POINTER(Itdb_Playlist), POINTER(Itdb_Track)]
    gpod.itdb_playlist_remove_track.restype = None
    gpod.itdb_track_remove.argtypes = [POINTER(Itdb_Track)]
    gpod.itdb_track_remove.restype = None
    return gpod, glib


@pytest.fixture(autouse=True)
def data_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep backups made by any test away from the user's own."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    return tmp_path / "data"


@pytest.fixture(autouse=True)
def cache_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep converted files away from the user's own cache. This folder doesn't exist yet."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return tmp_path / "cache/gonk"


@pytest.fixture(autouse=True)
def config_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep tests from reading the user's own config file. This one doesn't exist yet."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    path = tmp_path / "config/gonk/config.toml"
    path.parent.mkdir(parents=True)
    return path


@pytest.fixture
def fake_ipod(tmp_path: Path) -> Path:
    """An empty iPod named TEST."""
    gpod, _ = writing_functions()
    mountpoint = tmp_path / "ipod"
    mountpoint.mkdir()
    assert gpod.itdb_init_ipod(os.fsencode(mountpoint), MINI_2G_MODEL, b"TEST", None)
    return mountpoint


def add_tracks(mountpoint: Path, tracks: list[dict[str, Any]], playlist_name: str) -> None:
    """Write tracks, given as Itdb_Track field values, and a playlist holding all of them."""
    gpod, glib = writing_functions()
    itdb = gpod.itdb_parse(os.fsencode(mountpoint), None)
    assert itdb
    try:
        master = gpod.itdb_playlist_mpl(itdb)
        playlist = gpod.itdb_playlist_new(playlist_name.encode(), False)
        gpod.itdb_playlist_add(itdb, playlist, -1)
        for fields in tracks:
            track = gpod.itdb_track_new()
            for name, value in fields.items():
                # libgpod frees its strings with g_free, so it needs its own copy.
                owned = glib.g_strdup(value.encode()) if isinstance(value, str) else value
                setattr(track.contents, name, owned)
            gpod.itdb_track_add(itdb, track, -1)
            gpod.itdb_playlist_add_track(master, track, -1)
            gpod.itdb_playlist_add_track(playlist, track, -1)
        assert gpod.itdb_write(itdb, None)
    finally:
        gpod.itdb_free(itdb)


@pytest.fixture
def no_libgpod(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Make loading any C library fail, as if libgpod weren't installed."""

    def fail(name: str) -> None:
        """Raise the error `CDLL` raises for a missing library."""
        raise OSError(f"{name}: cannot open shared object file")

    monkeypatch.setattr(_lib, "CDLL", fail)
    _lib.load.cache_clear()
    yield
    _lib.load.cache_clear()
