from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from audio_files import make_flac, make_m4a, make_mp3, make_opus, make_vorbis
from mutagen import id3
from mutagen.flac import FLAC
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis

from gonk.tags import TagError, Tags, read_tags

EXPECTED: Tags = {
    "title": ["Duet"],
    "artist": ["Björk & 日本"],
    "artists": ["Björk", "日本"],
    "album": ["Homogenic"],
    "album artist": ["Various Artists"],
    "genre": ["Electronic"],
    "composer": ["Sjón"],
    "comment": ["Nice"],
    "grouping": ["Singles"],
    "date": ["1997-09-22"],
    "originalyear": ["1995"],
    "tracknumber": ["4"],
    "totaltracks": ["9"],
    "discnumber": ["1"],
    "totaldiscs": ["2"],
    "itunescompilation": ["1"],
    "titlesortorder": ["Duet, sorted"],
    "artistsortorder": ["Bjork"],
    "albumsortorder": ["Homogenic, sorted"],
    "albumartistsortorder": ["Various"],
    "composersortorder": ["Sjon"],
    "filename": ["04 Duet"],
}

ID3_FRAMES = [
    id3.TIT2(3, ["Duet"]),
    id3.TPE1(3, ["Björk & 日本"]),
    id3.TXXX(3, desc="Artists", text=["Björk", "日本"]),
    id3.TALB(3, ["Homogenic"]),
    id3.TPE2(3, ["Various Artists"]),
    id3.TCON(3, ["Electronic"]),
    id3.TCOM(3, ["Sjón"]),
    id3.COMM(3, lang="eng", desc="", text=["Nice"]),
    id3.COMM(3, lang="eng", desc="iTunNORM", text=["0000 0000"]),
    id3.TIT1(3, ["Singles"]),
    id3.TDRC(3, ["1997-09-22"]),
    id3.TXXX(3, desc="originalyear", text=["1995"]),
    id3.TRCK(3, ["4/9"]),
    id3.TPOS(3, ["1/2"]),
    id3.TCMP(3, ["1"]),
    id3.TSOT(3, ["Duet, sorted"]),
    id3.TSOP(3, ["Bjork"]),
    id3.TSOA(3, ["Homogenic, sorted"]),
    id3.TSO2(3, ["Various"]),
    id3.TSOC(3, ["Sjon"]),
]


# The names MusicBrainz Picard writes to FLAC and Ogg files.
PICARD_TAGS = {
    "TITLE": "Duet",
    "ARTIST": "Björk & 日本",
    "ARTISTS": ["Björk", "日本"],
    "ALBUM": "Homogenic",
    "ALBUMARTIST": "Various Artists",
    "GENRE": "Electronic",
    "COMPOSER": "Sjón",
    "COMMENT": "Nice",
    "GROUPING": "Singles",
    "DATE": "1997-09-22",
    "ORIGINALYEAR": "1995",
    "TRACKNUMBER": "4",
    "TRACKTOTAL": "9",
    "TOTALTRACKS": "9",
    "DISCNUMBER": "1",
    "DISCTOTAL": "2",
    "COMPILATION": "1",
    "TITLESORT": "Duet, sorted",
    "ARTISTSORT": "Bjork",
    "ALBUMSORT": "Homogenic, sorted",
    "ALBUMARTISTSORT": "Various",
    "COMPOSERSORT": "Sjon",
}


@pytest.fixture
def flac(tmp_path: Path) -> Path:
    """A FLAC file tagged by MusicBrainz Picard."""
    audio = FLAC(make_flac(tmp_path / "04 Duet.flac"))
    audio.update(PICARD_TAGS)
    audio.save()
    return tmp_path / "04 Duet.flac"


def tag_mp3(path: Path, *frames: id3.Frame) -> Path:
    """Write an MP3 file with these ID3 frames."""
    audio = MP3(make_mp3(path))
    audio.add_tags()
    for frame in frames:
        audio.tags.add(frame)
    audio.save()
    return path


def make_tagged_mp3(path: Path, version: int) -> Path:
    """Write an MP3 file tagged with ID3v2.3 or ID3v2.4."""
    audio = MP3(make_mp3(path))
    audio.add_tags()
    for frame in ID3_FRAMES:
        audio.tags.add(frame)
    if version == 3:
        audio.tags.update_to_v23()
        # mutagen drops the sort frames here, but taggers do write them to ID3v2.3.
        for frame in ID3_FRAMES:
            if frame.FrameID.startswith("TSO"):
                audio.tags.add(frame)
    audio.save(v2_version=version, v23_sep=None)
    return path


@pytest.fixture
def m4a(tmp_path: Path) -> Path:
    """An M4A file with the tags iTunes and Picard write."""
    path = make_m4a(tmp_path / "04 Duet.m4a")
    audio = MP4(path)
    audio.add_tags()
    audio.tags.update(
        {
            "©nam": ["Duet"],
            "©ART": ["Björk & 日本"],
            "----:com.apple.iTunes:ARTISTS": ["Björk".encode(), "日本".encode()],
            "©alb": ["Homogenic"],
            "aART": ["Various Artists"],
            "©gen": ["Electronic"],
            "©wrt": ["Sjón"],
            "©cmt": ["Nice"],
            "©grp": ["Singles"],
            "©day": ["1997-09-22"],
            "----:com.apple.iTunes:ORIGINALYEAR": [b"1995"],
            "trkn": [(4, 9)],
            "disk": [(1, 2)],
            "cpil": True,
            "sonm": ["Duet, sorted"],
            "soar": ["Bjork"],
            "soal": ["Homogenic, sorted"],
            "soaa": ["Various"],
            "soco": ["Sjon"],
        }
    )
    audio.save()
    return path


def test_flac(flac: Path) -> None:
    """Picard's FLAC names become the usual ones."""
    assert read_tags(flac) == EXPECTED


@pytest.mark.parametrize("version", [3, 4])
def test_mp3(tmp_path: Path, version: int) -> None:
    """ID3v2.3 and ID3v2.4 give the same tags, without comments that hold program data."""
    path = make_tagged_mp3(tmp_path / "04 Duet.mp3", version)
    assert read_tags(path) == EXPECTED


def test_m4a(m4a: Path) -> None:
    """M4A atoms give the same names as the other formats."""
    assert read_tags(m4a) == EXPECTED


def test_m4b(m4a: Path) -> None:
    """Audiobooks are M4A files with another extension."""
    assert read_tags(m4a.rename(m4a.with_suffix(".m4b"))) == EXPECTED


@pytest.mark.parametrize(("make", "kind"), [(make_vorbis, OggVorbis), (make_opus, OggOpus)])
def test_ogg(tmp_path: Path, make: Callable[[Path], Path], kind: Any) -> None:
    """Ogg files can hold Vorbis or Opus audio, and use the same tag names as FLAC."""
    audio = kind(make(tmp_path / "04 Duet.ogg"))
    audio.update(PICARD_TAGS)
    audio.save()
    assert read_tags(tmp_path / "04 Duet.ogg") == EXPECTED


def test_original_date(tmp_path: Path) -> None:
    """The original date has the same name in FLAC and MP3 files."""
    flac = FLAC(make_flac(tmp_path / "a.flac"))
    flac["ORIGINALDATE"] = "1995-06-13"
    flac.save()
    mp3 = tag_mp3(tmp_path / "a.mp3", id3.TDOR(3, ["1995-06-13"]))
    for path in (tmp_path / "a.flac", mp3):
        assert read_tags(path)["original release date"] == ["1995-06-13"]


@pytest.mark.parametrize("make", [make_flac, make_mp3, make_m4a, make_vorbis, make_opus])
def test_file_without_tags(tmp_path: Path, make: Callable[[Path], Path]) -> None:
    """An untagged file only has its file name."""
    assert read_tags(make(tmp_path / "a.b.audio")) == {"filename": ["a.b"]}


def test_cleared_flags_and_numbers_are_missing(tmp_path: Path) -> None:
    """M4A stores "not a compilation" and "no total", which other formats leave out."""
    audio = MP4(make_m4a(tmp_path / "a.m4a"))
    audio.add_tags()
    audio.tags.update({"cpil": False, "trkn": [(3, 0)], "disk": [(0, 0)]})
    audio.save()
    assert read_tags(tmp_path / "a.m4a") == {"tracknumber": ["3"], "filename": ["a"]}


def test_tags_without_values_are_missing(tmp_path: Path) -> None:
    """An M4A tag can exist without holding any value."""
    audio = MP4(make_m4a(tmp_path / "a.m4a"))
    audio.add_tags()
    audio.tags.update({"©nam": [], "trkn": [], "----:com.apple.iTunes:TRACKNUMBER": []})
    audio.save()
    assert read_tags(tmp_path / "a.m4a") == {"filename": ["a"]}


def test_files_that_cannot_be_read(tmp_path: Path) -> None:
    """Missing, damaged and unsupported files raise the same error type."""
    with pytest.raises(TagError, match="no such file"):
        read_tags(tmp_path / "missing.mp3")
    with pytest.raises(TagError, match="This is a folder"):
        read_tags(tmp_path)
    text = tmp_path / "notes.txt"
    text.write_text("not music")
    with pytest.raises(TagError, match="Not a FLAC, MP3, M4A, Ogg Vorbis or Opus file"):
        read_tags(text)
    damaged = tmp_path / "damaged.flac"
    damaged.write_bytes(b"fLaC\x00\x00")
    with pytest.raises(TagError, match="Could not read the file"):
        read_tags(damaged)


def test_unexpected_error_from_mutagen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A damaged file can make mutagen raise errors that aren't its own."""

    def fail(path: Path) -> None:
        """Raise what mutagen raised for a damaged M4A file."""
        raise ValueError("cannot fit 'int' into an offset-sized integer")

    monkeypatch.setattr("mutagen.File", fail)
    with pytest.raises(TagError, match="Could not read the file: cannot fit"):
        read_tags(make_m4a(tmp_path / "a.m4a"))


def test_blank_values_do_not_hide_filled_ones(tmp_path: Path) -> None:
    """A blank tag counts as missing, so the same tag under another name is used."""
    audio = FLAC(make_flac(tmp_path / "a.flac"))
    audio.update({"ALBUM ARTIST": "", "ALBUMARTIST": "VA", "TRACKNUMBER": ["", "3/"]})
    audio.update({"TOTALTRACKS": " ", "TRACKTOTAL": "9", "DISCNUMBER": "1/"})
    audio.save()
    assert read_tags(tmp_path / "a.flac") == {
        "album artist": ["VA"],
        "tracknumber": ["3"],
        "totaltracks": ["9"],
        "discnumber": ["1"],
        "filename": ["a"],
    }


def test_standard_tag_wins_over_a_custom_one(tmp_path: Path) -> None:
    """Some programs store a value twice, and it should appear once."""
    mp3 = tag_mp3(
        tmp_path / "a.mp3",
        id3.TXXX(3, desc="ALBUM ARTIST", text=["Custom"]),
        id3.TPE2(3, ["Standard"]),
        id3.COMM(3, lang="eng", desc="", text=["Nice"]),
        id3.COMM(3, lang="XXX", desc="", text=["Nice"]),
    )
    m4a = MP4(make_m4a(tmp_path / "a.m4a"))
    m4a.add_tags()
    m4a.tags.update({"----:com.apple.iTunes:ALBUM ARTIST": [b"Custom"], "aART": ["Standard"]})
    m4a.tags["©cmt"] = ["Nice"]
    m4a.save()
    for path in (mp3, tmp_path / "a.m4a"):
        expected = {"album artist": ["Standard"], "comment": ["Nice"], "filename": ["a"]}
        assert read_tags(path) == expected


def test_grouping_from_new_itunes_versions(tmp_path: Path) -> None:
    """iTunes 12.5 moved the grouping to GRP1, and uses TIT1 for the name of a work."""
    path = tag_mp3(tmp_path / "a.mp3", id3.TIT1(3, ["Work"]), id3.GRP1(3, ["Group"]))
    assert read_tags(path)["grouping"] == ["Group"]


def test_id3v1_comment(tmp_path: Path) -> None:
    """The comment is read from a file that only has the oldest kind of tag."""
    path = make_mp3(tmp_path / "a.mp3")
    fields = [b"Title", b"Artist", b"Album"]
    tag = b"TAG" + b"".join(field.ljust(30, b"\0") for field in fields)
    path.write_bytes(path.read_bytes() + tag + b"1997" + b"Hello".ljust(30, b"\0") + b"\x11")
    tags = read_tags(path)
    assert tags["title"] == ["Title"]
    assert tags["comment"] == ["Hello"]
    assert tags["genre"] == ["Rock"]


def test_mp3_date_that_starts_with_the_day(tmp_path: Path) -> None:
    """mutagen would read the day as the year 22, which is worse than no year."""
    path = tag_mp3(tmp_path / "a.mp3", id3.TDRC(3, ["22/09/1997"]))
    assert "date" not in read_tags(path)


def test_custom_total_does_not_replace_the_standard_one(tmp_path: Path) -> None:
    """The total in 4/9 is part of the standard tag, so it wins like any other."""
    total = id3.TXXX(3, desc="TOTALTRACKS", text=["12"])
    tags = read_tags(tag_mp3(tmp_path / "a.mp3", id3.TRCK(3, ["4 / 9"]), total))
    assert tags["tracknumber"] == ["4"]
    assert tags["totaltracks"] == ["9"]


def test_year_tag_is_used_as_the_date(tmp_path: Path) -> None:
    """Some programs write YEAR instead of DATE."""
    audio = FLAC(make_flac(tmp_path / "a.flac"))
    audio["YEAR"] = "1997"
    audio.save()
    assert read_tags(tmp_path / "a.flac")["date"] == ["1997"]
    audio["DATE"] = "2003"
    audio.save()
    assert read_tags(tmp_path / "a.flac")["date"] == ["2003"]


def test_less_common_tags(tmp_path: Path) -> None:
    """Tags that aren't iPod fields can still be used in scripts."""
    mp3 = tag_mp3(
        tmp_path / "a.mp3",
        id3.TBPM(3, ["120"]),
        id3.TPE3(3, ["Conductor"]),
        id3.TDRL(3, ["1997-09-22"]),
        id3.TCOP(3, ["Label"]),
    )
    assert read_tags(mp3) == {
        "bpm": ["120"],
        "conductor": ["Conductor"],
        "release date": ["1997-09-22"],
        "copyright": ["Label"],
        "filename": ["a"],
    }
    m4a = MP4(make_m4a(tmp_path / "a.m4a"))
    m4a.add_tags()
    m4a.tags.update({"tmpo": [120], "cprt": ["Label"]})
    m4a.save()
    expected = {"bpm": ["120"], "copyright": ["Label"], "filename": ["a"]}
    assert read_tags(tmp_path / "a.m4a") == expected
    m4a["tmpo"] = [0]
    m4a.save()
    assert "bpm" not in read_tags(tmp_path / "a.m4a")


@pytest.mark.parametrize(("version", "genre"), [(3, "(17)"), (4, "17")])
def test_genre_stored_as_a_number(tmp_path: Path, version: int, genre: str) -> None:
    """Old MP3 tags hold a number from a fixed list, which mutagen turns into a name."""
    path = make_mp3(tmp_path / "a.mp3")
    text = b"\0" + genre.encode()
    frame = b"TCON" + len(text).to_bytes(4, "big") + bytes(2) + text
    header = b"ID3" + bytes([version, 0, 0]) + len(frame).to_bytes(4, "big")
    path.write_bytes(header + frame + path.read_bytes())
    assert read_tags(path)["genre"] == ["Rock"]


def test_custom_m4a_tag_that_is_not_text(tmp_path: Path) -> None:
    """Custom M4A tags can hold any bytes, which shouldn't make the file unreadable."""
    audio = MP4(make_m4a(tmp_path / "a.m4a"))
    audio.add_tags()
    audio["----:com.apple.iTunes:DATA"] = [b"\xff"]
    audio.save()
    assert read_tags(tmp_path / "a.m4a")["data"] == ["\ufffd"]
