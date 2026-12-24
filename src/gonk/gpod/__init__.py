"""Python API over libgpod. This is the only package that uses ctypes."""

from gonk.gpod._lib import LibgpodNotFoundError
from gonk.gpod.db import Database, DatabaseError, Playlist, Track

__all__ = ["Database", "DatabaseError", "LibgpodNotFoundError", "Playlist", "Track"]
