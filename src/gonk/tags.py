"""Read tags from music files, using foobar2000's field names for every format."""

import os
from pathlib import Path
from typing import Any

import mutagen
from mutagen.flac import FLAC
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis

from gonk.errors import GonkError
from gonk.types import StrPath

Tags = dict[str, list[str]]

# From https://wiki.hydrogenaudio.org/index.php?title=Foobar2000:ID3_Tag_Mapping
ID3_NAMES = {
    "TIT2": "title",
    "TPE1": "artist",
    "TALB": "album",
    "TPE2": "album artist",
    "TCON": "genre",
    "TCOM": "composer",
    "GRP1": "grouping",
    "TDRC": "date",
    "TDOR": "original release date",
    "TRCK": "tracknumber",
    "TPOS": "discnumber",
    "TCMP": "itunescompilation",
    "TSOT": "titlesortorder",
    "TSOP": "artistsortorder",
    "TSOA": "albumsortorder",
    "TSO2": "albumartistsortorder",
    "TSOC": "composersortorder",
    "TBPM": "bpm",
    "TCOP": "copyright",
    "TDRL": "release date",
    "TENC": "encoded by",
    "TEXT": "lyricist",
    "TIT3": "subtitle",
    "TKEY": "initial key",
    "TLAN": "language",
    "TMED": "media type",
    "TOAL": "original album",
    "TOPE": "original artist",
    "TOWN": "owner",
    "TPE3": "conductor",
    "TPE4": "remixed by",
    "TPUB": "publisher",
    "TRSN": "radio station",
    "TRSO": "radio station owner",
    "TSRC": "isrc",
    "TSSE": "encoding settings",
    "TSST": "set subtitle",
}

MP4_NAMES = {
    "©nam": "title",
    "©ART": "artist",
    "©alb": "album",
    "aART": "album artist",
    "©gen": "genre",
    "©wrt": "composer",
    "©cmt": "comment",
    "©grp": "grouping",
    "©day": "date",
    "sonm": "titlesortorder",
    "soar": "artistsortorder",
    "soal": "albumsortorder",
    "soaa": "albumartistsortorder",
    "soco": "composersortorder",
    "tmpo": "bpm",
    "cprt": "copyright",
}

# Names that MusicBrainz Picard writes, mostly to FLAC and Ogg files.
ALIASES = {
    "albumartist": "album artist",
    "tracktotal": "totaltracks",
    "disctotal": "totaldiscs",
    "compilation": "itunescompilation",
    "originaldate": "original release date",
    "titlesort": "titlesortorder",
    "artistsort": "artistsortorder",
    "albumsort": "albumsortorder",
    "albumartistsort": "albumartistsortorder",
    "composersort": "composersortorder",
}


class TagError(GonkError):
    """A file's tags couldn't be read."""


def read_tags(path: StrPath) -> Tags:
    """Read a file's tags, with names in lower case. Raises `TagError` if it can't."""
    if os.path.isdir(path):
        raise TagError("This is a folder. gonk only takes files")
    if not os.path.isfile(path):
        raise TagError("There is no such file")
    try:
        audio = mutagen.File(path)
    except Exception as error:
        # Damaged files can make mutagen raise almost anything, not only MutagenError.
        raise TagError(f"Could not read the file: {error}") from error

    if isinstance(audio, (FLAC, OggVorbis, OggOpus)):
        sources = [_vorbis_tags(audio)]
    elif isinstance(audio, MP3):
        sources = _id3_tags(audio)
    elif isinstance(audio, MP4):
        sources = _mp4_tags(audio)
    else:
        raise TagError("Not a FLAC, MP3, M4A, Ogg Vorbis or Opus file")

    tags: Tags = {}
    for source in sources:
        # Earlier sources win, so a custom tag never replaces a standard one.
        for name, values in _tidy_tags(source).items():
            tags.setdefault(name, values)
    if "year" in tags:
        tags.setdefault("date", tags["year"])
    tags["filename"] = [Path(path).stem]
    return tags


def _vorbis_tags(audio: Any) -> Tags:
    """Return the tags of a FLAC or Ogg file, which already have readable names."""
    tags: Tags = {}
    for name, value in audio.tags or []:
        tags.setdefault(name.lower(), []).append(value)
    return tags


def _id3_tags(audio: Any) -> list[Tags]:
    """Return the tags of an MP3 file: the standard ones, then the ones to fall back to.

    mutagen has already converted ID3v2.3 frames to v2.4.
    """
    standard: Tags = {}
    fallback: Tags = {}
    for frame in (audio.tags or {}).values():
        kind = frame.FrameID
        if kind == "TXXX":
            _add_new_values(fallback, frame.desc.lower(), frame.text)
        elif kind == "TIT1":
            # iTunes 12.5 moved the grouping to GRP1, but other programs still use TIT1.
            _add_new_values(fallback, "grouping", frame.text)
        elif kind == "COMM":
            # Comments with another description are mostly data that programs keep there.
            if not frame.desc:
                _add_new_values(standard, "comment", frame.text)
            elif frame.desc == "ID3v1 Comment":
                _add_new_values(fallback, "comment", frame.text)
        elif kind in ("TDRC", "TDOR", "TDRL"):
            # mutagen reads 22/09/1997 as the year 22.
            dates = [str(date) for date in frame.text if (date.year or 0) >= 1000]
            _add_new_values(standard, ID3_NAMES[kind], dates)
        elif kind in ID3_NAMES:
            _add_new_values(standard, ID3_NAMES[kind], frame.text)
    return [standard, fallback]


def _mp4_tags(audio: Any) -> list[Tags]:
    """Return the tags of an M4A or M4B file: the standard ones, then the custom ones."""
    standard: Tags = {}
    custom: Tags = {}
    for key, values in (audio.tags or {}).items():
        if key in MP4_NAMES:
            # The tempo is a number, and 0 means there is none.
            standard[MP4_NAMES[key]] = [str(value) for value in values if value]
        elif key.startswith("----:"):
            name = key.split(":", 2)[2].lower()
            texts = [bytes(value).decode("utf-8", errors="replace") for value in values]
            _add_new_values(custom, name, texts)
        elif key == "cpil" and values:
            standard["itunescompilation"] = ["1"]
        elif key in ("trkn", "disk") and values:
            number, total = values[0]
            kind = "track" if key == "trkn" else "disc"
            if number:
                standard[f"{kind}number"] = [str(number)]
            if total:
                standard[f"total{kind}s"] = [str(total)]
    return [standard, custom]


def _add_new_values(tags: Tags, name: str, values: list[str]) -> None:
    """Add the values a tag doesn't have yet. Files can hold the same tag more than once."""
    known = tags.setdefault(name, [])
    known.extend(value for value in values if value not in known)


def _tidy_tags(source: Tags) -> Tags:
    """Drop blank values, use the usual names, and split numbers such as 4/9."""
    tags: Tags = {}
    for name, values in source.items():
        filled = [value for value in values if value.strip()]
        if filled:
            tags[name] = filled
    _rename_aliases(tags)
    _split_number_and_total(tags, "tracknumber", "totaltracks")
    _split_number_and_total(tags, "discnumber", "totaldiscs")
    return tags


def _rename_aliases(tags: Tags) -> None:
    """Give tags their usual names. Picard can write both, and then the usual one is kept."""
    for alias, name in ALIASES.items():
        if alias in tags:
            tags.setdefault(name, tags.pop(alias))


def _split_number_and_total(tags: Tags, number_name: str, total_name: str) -> None:
    """Split a number such as 4/9 into a number and a total."""
    if number_name in tags:
        number, slash, total = tags[number_name][0].partition("/")
        if slash:
            tags[number_name] = [number.strip()]
            if total.strip():
                tags.setdefault(total_name, [total.strip()])
