from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from audio_files import make_flac, make_m4a, make_mp3
from mutagen.easymp4 import EasyMP4
from mutagen.id3 import ID3, TIT2, ID3v1SaveOptions

from gonk.audio import read_audio
from gonk.gpod import Track
from gonk.mapping import TagMapping
from gonk.matching import MatchError, Matches, list_music_files, match_songs
from gonk.source_record import Source

PLAIN = TagMapping({})
YEAR_FIRST = TagMapping({"album": "[$year(%date%): ]%album%"})

JOGA = Track(
    title="Jóga",
    artist="Björk",
    album="Homogenic",
    album_artist="",
    genre="",
    composer="",
    comment="",
    grouping="",
    sort_title="",
    sort_artist="",
    sort_album="",
    sort_album_artist="",
    sort_composer="",
    compilation=False,
    year=1997,
    track_number=2,
    track_total=0,
    disc_number=1,
    disc_total=2,
    ipod_path=":iPod_Control:Music:F00:joga.m4a",
    length_ms=305_000,
    bitrate_kbps=256,
    size_bytes=1,
    is_podcast=False,
)


def make_song(path: Path, *, seconds: int = 305, **tags: str) -> str:
    """Create an M4A file, which has the tags of `JOGA` unless others are given."""
    make_m4a(path, seconds=seconds)
    audio = EasyMP4(path)
    known = {"title": "Jóga", "artist": "Björk", "album": "Homogenic", "date": "1997"}
    audio.update({**known, "tracknumber": "2", "discnumber": "1/2", **tags})
    audio.save()
    return str(path)


def match(songs: dict[int, Track], paths: list[str], **options: Any) -> Matches:
    """Match songs with files, by default without a record and with the plain mapping."""
    return match_songs(songs, options.pop("recorded", {}), paths, [PLAIN], **options)


def paths_in(matches: Matches) -> dict[int, str]:
    """Return the path of each song's file."""
    return {track_id: file.path for track_id, file in matches.files.items()}


def test_songs_are_matched_by_tags(tmp_path: Path) -> None:
    """Each song gets its own file. Songs and files without a partner are left out."""
    joga = make_song(tmp_path / "1.m4a")
    hunter = make_song(tmp_path / "2.m4a", title="Hunter")
    other = make_song(tmp_path / "3.m4a", title="Other")
    unknown = replace(JOGA, title="Unknown")
    songs = {1: replace(JOGA, title="Hunter"), 2: JOGA, 3: unknown}
    result = match(songs, [joga, hunter, other])
    assert paths_in(result) == {1: hunter, 2: joga}
    assert result.files[2].tags["title"] == ["Jóga"]
    assert (result.unclear, result.unmatched, result.unreadable) == ([], [unknown], [])


@pytest.mark.parametrize(
    "different",
    [
        {"title": "Joga"},
        {"artist": "Bjork"},
        {"album": "1997: Homogenic"},
        {"track_number": 3},
        {"disc_number": 2},
        {"length_ms": 307_001},
    ],
)
def test_other_songs_do_not_match(tmp_path: Path, different: dict[str, Any]) -> None:
    """One difference is enough to tell songs apart."""
    song = replace(JOGA, **different)
    assert match({1: song}, [make_song(tmp_path / "1.m4a")]).unmatched == [song]


def test_other_details_do_not_matter(tmp_path: Path) -> None:
    """A song still matches if other tags changed, or if encoding made it a little longer."""
    song = replace(JOGA, genre="Pop", year=1998, length_ms=307_000, size_bytes=5)
    assert match({1: song}, [make_song(tmp_path / "1.m4a")]).files


@pytest.mark.parametrize(
    ("on_ipod", "in_file", "fits"),
    [(0, "1", True), (1, "0", True), (0, "2", False), (2, "0", False)],
)
def test_missing_disc_number(tmp_path: Path, on_ipod: int, in_file: str, fits: bool) -> None:
    """An album with one disc may have no disc number, so that is the same as disc 1."""
    song = replace(JOGA, disc_number=on_ipod)
    file = make_song(tmp_path / "1.m4a", discnumber=in_file)
    assert bool(match({1: song}, [file]).files) == fits


def test_every_mapping_is_tried(tmp_path: Path) -> None:
    """Songs that were added with different mappings are all found, and each only once."""
    joga = make_song(tmp_path / "1.m4a")
    hunter = make_song(tmp_path / "2.m4a", title="Hunter")
    songs = {1: replace(JOGA, album="1997: Homogenic"), 2: replace(JOGA, title="Hunter")}
    result = match_songs(songs, {}, [joga, hunter], [PLAIN, YEAR_FIRST, PLAIN])
    assert paths_in(result) == {1: joga, 2: hunter}


def test_two_files_for_one_song(tmp_path: Path) -> None:
    """gonk doesn't guess which file is the right one if they would give different tags."""
    files = [make_song(tmp_path / "1.m4a"), make_song(tmp_path / "2.m4a", genre="Pop")]
    result = match({1: JOGA}, files)
    assert (result.files, result.unclear, result.unmatched) == ({}, [JOGA], [])


def test_files_with_the_same_tags(tmp_path: Path) -> None:
    """Either file gives the right tags, so each song gets the one that is closest in length."""
    longer = make_song(tmp_path / "1.m4a", seconds=306)
    shorter = make_song(tmp_path / "2.m4a", seconds=305)
    songs = {1: JOGA, 2: replace(JOGA, length_ms=306_000)}
    result = match(songs, [longer, shorter])
    assert paths_in(result) == {1: shorter, 2: longer}
    assert result.unclear == []


def test_same_song_twice(tmp_path: Path) -> None:
    """Both songs have the same tags on the iPod, so they can share a file."""
    path = make_song(tmp_path / "1.m4a", genre="Pop")
    assert paths_in(match({1: JOGA, 2: JOGA}, [path])) == {1: path, 2: path}
    other = replace(JOGA, year=2017)
    assert match({1: JOGA, 2: other}, [path]).unclear == [JOGA, other]


def test_two_songs_for_one_file(tmp_path: Path) -> None:
    """Also if the songs only fit with different mappings."""
    dated = replace(JOGA, album="1997: Homogenic")
    first = make_song(tmp_path / "1.m4a")
    result = match_songs({1: JOGA, 2: dated}, {}, [first], [PLAIN, YEAR_FIRST])
    assert (result.files, result.unclear) == ({}, [JOGA, dated])


def test_file_that_fits_different_songs(tmp_path: Path) -> None:
    """Neither song gets a file, even if one of them also matches a file of its own."""
    for_both = make_song(tmp_path / "1.m4a", seconds=306, genre="Pop")
    for_one = make_song(tmp_path / "2.m4a", seconds=304, genre="Rock")
    songs = {1: JOGA, 2: replace(JOGA, length_ms=307_000, year=2017)}
    result = match(songs, [for_both, for_one])
    assert (result.files, result.unclear) == ({}, list(songs.values()))


def test_different_songs_with_the_same_tags(tmp_path: Path) -> None:
    """A wrong file would be remembered, and give the song wrong tags once they are corrected."""
    file = make_song(tmp_path / "1.m4a", seconds=305)
    other = replace(JOGA, length_ms=306_500)
    result = match({1: JOGA, 2: other}, [file])
    assert (paths_in(result), result.unclear) == ({1: file}, [other])
    other_file = make_song(tmp_path / "other.m4a", seconds=306)
    result = match({1: JOGA, 2: other}, [file], recorded={2: Source(other_file, 306_000)})
    assert paths_in(result) == {1: file, 2: other_file}


def test_same_file_twice(tmp_path: Path) -> None:
    """A file that is given again, also through a link, doesn't make its song unclear."""
    path = make_song(tmp_path / "1.m4a")
    (tmp_path / "link.m4a").symlink_to(path)
    assert match({1: JOGA}, [path, path, str(tmp_path / "link.m4a")]).files


def recorded(path: str | Path, seconds: int = 305) -> Source:
    """Return a record of a source file."""
    return Source(str(path), seconds * 1000)


def test_recorded_file_is_used(tmp_path: Path) -> None:
    """It needs no matching tags, and doesn't have to be given."""
    path = make_song(tmp_path / "1.m4a", title="New title")
    removed = make_song(tmp_path / "2.m4a", title="Removed from the iPod")
    record = {1: recorded(path), 2: recorded(removed)}
    assert paths_in(match({1: JOGA}, [], recorded=record)) == {1: path}
    assert paths_in(match({1: JOGA}, [path], recorded=record)) == {1: path}


def test_recorded_mp3_that_got_tags(tmp_path: Path) -> None:
    """Without a length in the file, ID3v1 tags at its end look like a little more music."""
    path = make_mp3(tmp_path / "1.mp3")
    length_before = read_audio(path).length_ms
    tags = ID3()
    tags.add(TIT2(text="Corrected title"))
    tags.save(path, v1=ID3v1SaveOptions.CREATE)
    assert read_audio(path).length_ms > length_before
    result = match({1: JOGA}, [], recorded={1: Source(str(path), length_before)})
    assert paths_in(result) == {1: str(path)}


def test_recorded_file_settles_what_is_unclear(tmp_path: Path) -> None:
    """A file with a song of its own can't also be the file of another song."""
    first, second = make_song(tmp_path / "1.m4a"), make_song(tmp_path / "2.m4a")
    result = match({1: JOGA, 2: JOGA}, [first, second], recorded={1: recorded(second)})
    assert paths_in(result) == {1: second, 2: first}


def test_given_file_before_a_recorded_one(tmp_path: Path) -> None:
    """The user can have copied the library and changed the copy, while the old one still exists."""
    old = make_song(tmp_path / "old.m4a")
    new = make_song(tmp_path / "new.m4a", genre="Pop")
    assert paths_in(match({1: JOGA}, [new], recorded={1: recorded(old)})) == {1: new}


def test_recorded_file_if_the_given_ones_are_unclear(tmp_path: Path) -> None:
    """The recorded file is still a sure match."""
    old, first = make_song(tmp_path / "0.m4a"), make_song(tmp_path / "1.m4a")
    new = [first, make_song(tmp_path / "2.m4a", genre="Pop")]
    result = match({1: JOGA}, new, recorded={1: recorded(old)})
    assert (paths_in(result), result.unclear) == ({1: old}, [])


@pytest.mark.parametrize("seconds", [None, 306])
def test_recorded_file_that_no_longer_fits(tmp_path: Path, seconds: int | None) -> None:
    """If the file was moved, or replaced by other music, the song is searched for by its tags.

    The other music can be about as long, for example after songs are numbered again.
    """
    old = tmp_path / "old.m4a"
    if seconds:
        make_song(old, seconds=seconds)
    new = make_song(tmp_path / "new.m4a")
    result = match({1: JOGA}, [new], recorded={1: recorded(old)})
    assert paths_in(result) == {1: new}
    assert result.unreadable == []
    assert match({1: JOGA}, [], recorded={1: recorded(old)}).unmatched == [JOGA]


def test_recorded_file_is_not_for_other_songs(tmp_path: Path) -> None:
    """A file that the user didn't give can't make another song unclear."""
    replaced = make_song(tmp_path / "old.m4a", title="Hunter")
    hunter = make_song(tmp_path / "new.m4a", title="Hunter")
    songs = {1: JOGA, 2: replace(JOGA, title="Hunter")}
    result = match(songs, [hunter], recorded={1: recorded(replaced, seconds=200)})
    assert paths_in(result) == {2: hunter}


def test_songs_without_tags(tmp_path: Path) -> None:
    """Unrelated songs can have the same file name, so their size has to match too."""
    path = make_mp3(tmp_path / "01.mp3")
    song = replace(
        JOGA, title="01", artist="", album="", track_number=0, disc_number=0, length_ms=130
    )
    assert match({1: song}, [str(path)]).unmatched
    assert match({1: replace(song, size_bytes=path.stat().st_size)}, [str(path)]).files
    only_a_space = TagMapping({"album": "[%album%] "})
    assert match_songs({1: song}, {}, [str(path)], [only_a_space]).unmatched


@pytest.mark.parametrize("options", [{"has_video": True}, {"aac_type": 5}, {"sample_rate": 96000}])
def test_files_that_gonk_cannot_add(tmp_path: Path, options: dict[str, Any]) -> None:
    """Another program may have added them, such as an audiobook with pictures for its chapters."""
    path = make_m4a(tmp_path / "Chapter 1.m4b", seconds=305, **options)
    audio = EasyMP4(path)
    audio.update({"title": "Jóga", "artist": "Björk", "album": "Homogenic", "tracknumber": "2"})
    audio.save()
    assert match({1: JOGA}, [str(path)]).files


def test_converted_songs_have_another_size(tmp_path: Path) -> None:
    """The size of a FLAC file says nothing about the song that was made from it."""
    path = make_flac(tmp_path / "01.flac")
    # A sample count of 305 seconds at 44.1 kHz. It is in the last 36 bits of 8 bytes.
    data = bytearray(path.read_bytes())
    data[21:26] = (int.from_bytes(data[21:26], "big") | 305 * 44100).to_bytes(5, "big")
    path.write_bytes(data)
    song = replace(
        JOGA, title="01", artist="", album="", track_number=0, disc_number=0, size_bytes=len(data)
    )
    assert match({1: song}, [str(path)]).unmatched == [song]
    tagged = TagMapping({"artist": "Björk"})
    song = replace(song, artist="Björk", size_bytes=1)
    assert match_songs({1: song}, {}, [str(path)], [tagged]).files


def test_unreadable_files_do_not_stop_the_others(tmp_path: Path) -> None:
    """One damaged file in a large library is reported, and the rest is still used."""
    bad = tmp_path / "bad.mp3"
    bad.write_bytes(b"not music")
    calls: list[tuple[int, int]] = []
    result = match(
        {1: JOGA},
        [str(bad), make_song(tmp_path / "1.m4a")],
        progress=lambda done, total: calls.append((done, total)),
    )
    assert result.files.keys() == {1}
    [error] = result.unreadable
    assert error.startswith(f"{bad}: ")
    assert calls == [(1, 2), (2, 2)]


def test_music_in_folders_is_listed(tmp_path: Path) -> None:
    """Folders are searched in order. Other files are left out, unless they are given by name."""
    for name in (
        "b/2.FLAC",
        "b/1.mp3",
        "c/5.oga",
        "c/6.M4B",
        "a/3.opus",
        "a/cover.jpg",
        "a/._3.opus",
        "4.ogg",
        ".Trash-1000/files/4.ogg",
        "...And Justice for All/...song.mp3",
    ):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).touch()
    given = str(tmp_path / "a/cover.jpg")
    names = [path.removeprefix(f"{tmp_path}/") for path in list_music_files([str(tmp_path), given])]
    assert names == [
        "4.ogg",
        "...And Justice for All/...song.mp3",
        "a/3.opus",
        "b/1.mp3",
        "b/2.FLAC",
        "c/5.oga",
        "c/6.M4B",
        "a/cover.jpg",
    ]


def test_folders_behind_links(tmp_path: Path) -> None:
    """They are searched too, but each folder only once, so a link to its parent doesn't loop."""
    (tmp_path / "disk/album").mkdir(parents=True)
    (tmp_path / "disk/album/1.mp3").touch()
    (tmp_path / "disk/album/up").symlink_to(tmp_path / "disk")
    (tmp_path / "music").mkdir()
    (tmp_path / "music/albums").symlink_to(tmp_path / "disk")
    folder = str(tmp_path / "music")
    assert list_music_files([folder, folder]) == [f"{folder}/albums/album/1.mp3"]


def test_missing_folder(tmp_path: Path) -> None:
    """A typing mistake shouldn't look like a folder without music."""
    with pytest.raises(MatchError, match="no such file or folder"):
        list_music_files([str(tmp_path / "missing")])


def test_folder_that_cannot_be_read(tmp_path: Path) -> None:
    """Otherwise its songs would be reported as having no file."""
    locked = tmp_path / "locked"
    locked.mkdir(mode=0)
    try:
        with pytest.raises(MatchError, match="locked: Permission denied"):
            list_music_files([str(tmp_path)])
    finally:
        locked.chmod(0o700)
