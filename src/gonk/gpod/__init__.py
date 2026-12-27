"""Python API over libgpod. This is the only package that uses ctypes."""

from gonk.gpod._lib import LibgpodNotFoundError
from gonk.gpod.db import Database, NewTrack, Playlist, Track
from gonk.gpod.errors import DatabaseError
from gonk.gpod.raw import lost_text
from gonk.gpod.snapshot import TrackChanges, has_other_changes

__all__ = [
    "Database",
    "DatabaseError",
    "LibgpodNotFoundError",
    "NewTrack",
    "Playlist",
    "Track",
    "TrackChanges",
    "has_other_changes",
    "lost_text",
]
