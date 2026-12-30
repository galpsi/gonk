"""Look up %field% references, including foobar2000's built-in fallbacks."""

import re
from collections.abc import Mapping
from typing import NamedTuple

# Tag names in lower case, each with its non-empty values.
Fields = Mapping[str, list[str]]

FALLBACKS = {
    "artist": ("artist", "album artist", "composer", "performer"),
    "album artist": ("album artist", "artist", "composer", "performer"),
    "album": ("album", "venue"),
    "title": ("title", "filename"),
    "track number": ("tracknumber",),
}


class Value(NamedTuple):
    """The result of evaluating part of a script. `truth` decides whether [sections] print."""

    text: str
    truth: bool


MISSING = Value("?", False)


def look_up_field(name: str, fields: Fields) -> Value:
    """Return the value of %name%, where `name` is in lower case."""
    if name == "track artist":
        artist, album_artist = (
            look_up_field("artist", fields),
            look_up_field("album artist", fields),
        )
        if artist == album_artist:
            return MISSING
        # foo_dop turns "A & B" into "B" when the album artist is "A".
        return Value(artist.text.removeprefix(f"{album_artist.text} & "), True)
    if name == "tracknumber":
        number = join_values(fields.get(name, []))
        return Value(f"0{number.text}", True) if re.fullmatch("[0-9]", number.text) else number
    for tag in FALLBACKS.get(name, (name,)):
        if tag in fields:
            return join_values(fields[tag])
    return MISSING


def join_values(values: list[str]) -> Value:
    """Join a tag's values the way foobar2000 displays them."""
    return Value(", ".join(values), True) if values else MISSING
