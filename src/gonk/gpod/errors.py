"""Errors that callers of the package can expect."""

from gonk.errors import GonkError


class DatabaseError(GonkError):
    """The iPod database couldn't be read or written."""
