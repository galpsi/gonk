"""What music files and the songs on an iPod have in common."""

import unicodedata
from typing import Any

from gonk.gpod import Track
from gonk.mapping import TagMapping
from gonk.tags import Tags

# Encoders add a little silence, so the same song can differ slightly in length.
SAME_LENGTH_MS = 2000

# Some mappings write "?" if a tag is missing.
MISSING_TEXTS = {"", "?"}


def tags_for_ipod(mapping: TagMapping, tags: Tags) -> dict[str, Any]:
    """Return the tags that a file gets on the iPod, by the name of the `Track` field."""
    mapped = mapping.apply(tags)
    return {
        **{field.replace(" ", "_"): storable_text(value) for field, value in mapped.text.items()},
        "compilation": mapped.compilation,
        "year": mapped.year,
        "track_number": mapped.track_number,
        "track_total": mapped.track_total,
        "disc_number": mapped.disc_number,
        "disc_total": mapped.disc_total,
    }


def is_same_song(track: Track, other: Track, size_is_known: bool) -> bool:
    """Return whether two tracks look like the same song."""
    # Without tags, unrelated songs can share a title such as "01", which is the file name.
    has_tags = not {comparable_text(track.artist), comparable_text(track.album)} <= MISSING_TEXTS
    if not has_tags and not (size_is_known and track.size_bytes == other.size_bytes):
        return False
    return (
        comparable_name(track.title, track.artist, track.album)
        == comparable_name(other.title, other.artist, other.album)
        # An album with one disc may have no disc number, which is 0 here.
        and (track.disc_number or 1) == (other.disc_number or 1)
        and track.track_number == other.track_number
        and is_same_length(track.length_ms, other.length_ms)
    )


def comparable_name(title: str, artist: str, album: str) -> tuple[str, str, str]:
    """Return the title, artist and album of a song in the form that is compared."""
    return comparable_text(title), comparable_text(artist), comparable_text(album)


def comparable_text(text: str) -> str:
    """Return text without what may differ in the same song: case, and spaces at the ends.

    Scripts such as `%title% [(%track artist%)]` leave a space, which nobody can see on the iPod.
    Accents can be stored in two ways, so they are all stored in the same way here.
    """
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", text.strip()).casefold())


def album_order(song: Track) -> tuple[str, str, int, int, str]:
    """Return what to sort songs by: artist, album, disc and track number, then title."""
    return (
        comparable_text(song.artist),
        comparable_text(song.album),
        song.disc_number or 1,
        song.track_number,
        comparable_text(song.title),
    )


def is_same_length(length_ms: int, other_ms: int) -> bool:
    """Return whether two lengths are close enough for the same song."""
    return abs(length_ms - other_ms) <= SAME_LENGTH_MS


def storable_text(text: str) -> str:
    """Return text as the database can hold it. A file name can have bytes that aren't text."""
    return text.encode("utf-8", errors="replace").decode().split("\0")[0]
