"""Load libgpod and GLib, and declare the C functions gonk calls."""

from ctypes import CDLL, POINTER, c_char_p, c_int, c_int32, c_void_p
from functools import cache
from typing import NamedTuple

from gonk.errors import GonkError
from gonk.gpod.structs import (
    GError,
    Itdb_IpodInfo,
    Itdb_iTunesDB,
    Itdb_Playlist,
    Itdb_SPLRule,
    Itdb_Track,
)


class LibgpodNotFoundError(GonkError):
    """libgpod, or the GLib it depends on, isn't installed."""


class Libraries(NamedTuple):
    """The loaded C libraries."""

    gpod: CDLL
    glib: CDLL


@cache
def load_libraries() -> Libraries:
    """Load on first use, so commands that don't touch an iPod work without libgpod."""
    try:
        gpod = CDLL("libgpod.so.4")
        glib = CDLL("libglib-2.0.so.0")
    except OSError as error:
        raise LibgpodNotFoundError(
            f"Could not load libgpod ({error}). On Debian or Ubuntu, install libgpod4t64."
        ) from error

    # Without these, ctypes assumes every function returns a 32-bit int and truncates pointers.
    gpod.itdb_parse.argtypes = [c_char_p, POINTER(POINTER(GError))]
    gpod.itdb_parse.restype = POINTER(Itdb_iTunesDB)
    gpod.itdb_write.argtypes = [POINTER(Itdb_iTunesDB), POINTER(POINTER(GError))]
    gpod.itdb_write.restype = c_int
    gpod.itdb_device_get_ipod_info.argtypes = [c_void_p]
    gpod.itdb_device_get_ipod_info.restype = POINTER(Itdb_IpodInfo)
    gpod.itdb_free.argtypes = [POINTER(Itdb_iTunesDB)]
    gpod.itdb_free.restype = None
    gpod.itdb_playlist_mpl.argtypes = [POINTER(Itdb_iTunesDB)]
    gpod.itdb_playlist_mpl.restype = POINTER(Itdb_Playlist)
    gpod.itdb_playlist_new.argtypes = [c_char_p, c_int]
    gpod.itdb_playlist_new.restype = POINTER(Itdb_Playlist)
    gpod.itdb_playlist_add.argtypes = [POINTER(Itdb_iTunesDB), POINTER(Itdb_Playlist), c_int32]
    gpod.itdb_playlist_add.restype = None
    gpod.itdb_playlist_add_track.argtypes = [POINTER(Itdb_Playlist), POINTER(Itdb_Track), c_int32]
    gpod.itdb_playlist_add_track.restype = None
    gpod.itdb_playlist_remove_track.argtypes = [POINTER(Itdb_Playlist), POINTER(Itdb_Track)]
    gpod.itdb_playlist_remove_track.restype = None
    gpod.itdb_track_new.argtypes = []
    gpod.itdb_track_new.restype = POINTER(Itdb_Track)
    gpod.itdb_track_add.argtypes = [POINTER(Itdb_iTunesDB), POINTER(Itdb_Track), c_int32]
    gpod.itdb_track_add.restype = None
    gpod.itdb_track_remove.argtypes = [POINTER(Itdb_Track)]
    gpod.itdb_track_remove.restype = None
    gpod.itdb_splr_get_action_type.argtypes = [POINTER(Itdb_SPLRule)]
    gpod.itdb_splr_get_action_type.restype = c_int
    gpod.itdb_splr_validate.argtypes = [POINTER(Itdb_SPLRule)]
    gpod.itdb_splr_validate.restype = None
    glib.g_strdup.argtypes = [c_char_p]
    glib.g_strdup.restype = c_void_p
    glib.g_free.argtypes = [c_void_p]
    glib.g_free.restype = None
    glib.g_error_free.argtypes = [POINTER(GError)]
    glib.g_error_free.restype = None
    return Libraries(gpod, glib)
