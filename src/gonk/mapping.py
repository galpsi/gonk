"""Turn a file's tags into the values an iPod track gets."""

import re
from collections.abc import Mapping
from dataclasses import dataclass

from gonk.errors import GonkError
from gonk.tags import Tags
from gonk.tf import Script, TitleFormatError

# title tag uses %title% field since it needs to fall back to the file name.
# The brackets leave a field empty if its tag is missing, instead of printing ?.
DEFAULT_SCRIPTS = {
    "title": "%title%",
    "artist": "[$meta(artist)]",
    "album": "[$meta(album)]",
    "album artist": "[$meta(album artist)]",
    "genre": "[$meta(genre)]",
    "composer": "[$meta(composer)]",
    "comment": "[$meta(comment)]",
    "grouping": "[$meta(grouping)]",
    "sort title": "[$meta(titlesortorder)]",
    "sort artist": "[$meta(artistsortorder)]",
    "sort album": "[$meta(albumsortorder)]",
    "sort album artist": "[$meta(albumartistsortorder)]",
    "sort composer": "[$meta(composersortorder)]",
    "compilation": "$if($stricmp($meta(album artist),various artists),1,%itunescompilation%)",
}

YEAR = Script("$year(%date%)")


class MappingError(GonkError):
    """A mapping has an unknown iPod field or a mistake in a script."""


@dataclass(frozen=True)
class MappedTrack:
    """What an iPod track gets. `text` has every text field, and missing numbers are 0."""

    text: dict[str, str]
    compilation: bool
    year: int
    track_number: int
    track_total: int
    disc_number: int
    disc_total: int


class TagMapping:
    """One script for each iPod field."""

    def __init__(self, scripts: Mapping[str, str]) -> None:
        """Use these scripts, and copy the matching tag for every other field.

        Raises `MappingError` if a field is unknown or a script has a mistake.
        """
        for field in scripts:
            if field not in DEFAULT_SCRIPTS:
                known = ", ".join(DEFAULT_SCRIPTS)
                raise MappingError(f"Unknown iPod field '{field}'. Choose from: {known}")
        self._sources = {**DEFAULT_SCRIPTS, **scripts}
        self._scripts: dict[str, Script] = {}
        for field, source in self._sources.items():
            try:
                self._scripts[field] = Script(source)
            except TitleFormatError as error:
                raise MappingError(f"Mistake in the script for {field}: {error}") from error

    @property
    def scripts(self) -> dict[str, str]:
        """The script of every field, also those that weren't given."""
        return dict(self._sources)

    def apply(self, tags: Tags) -> MappedTrack:
        """Run the scripts on a file's tags."""
        text = {field: script.format(tags) for field, script in self._scripts.items()}
        return MappedTrack(
            compilation=_leading_number(text.pop("compilation")) != 0,
            text=text,
            year=_leading_number(YEAR.format(tags)),
            track_number=_read_tag_number(tags, "tracknumber"),
            track_total=_read_tag_number(tags, "totaltracks"),
            disc_number=_read_tag_number(tags, "discnumber"),
            disc_total=_read_tag_number(tags, "totaldiscs"),
        )


def _read_tag_number(tags: Tags, name: str) -> int:
    """Read a tag as a number that isn't negative, or 0 if it is missing."""
    return max(_leading_number(tags[name][0]), 0) if name in tags else 0


def _leading_number(text: str) -> int:
    """Read the number a text starts with, or 0. Nine digits always fit in an iPod's database."""
    match = re.match(r"\s*-?[0-9]{1,9}", text)
    return int(match[0]) if match else 0
