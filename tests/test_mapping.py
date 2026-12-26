import pytest

from gonk.mapping import MappedTrack, MappingError, TagMapping

TAGS = {
    "title": ["Hyperballad"],
    "artist": ["Björk"],
    "album": ["Post"],
    "album artist": ["Björk Guðmundsdóttir"],
    "genre": ["Electronic"],
    "composer": ["Nellee Hooper"],
    "comment": ["Nice"],
    "grouping": ["Singles"],
    "titlesortorder": ["Hyperballad, sorted"],
    "artistsortorder": ["Bjork"],
    "albumsortorder": ["Post, sorted"],
    "albumartistsortorder": ["Gudmundsdottir"],
    "composersortorder": ["Hooper"],
    "itunescompilation": ["1"],
    "date": ["1995-06-13"],
    "tracknumber": ["2"],
    "totaltracks": ["11"],
    "discnumber": ["3"],
    "totaldiscs": ["4"],
}


def test_copies_tags_without_scripts() -> None:
    """Every field without a script gets the matching tag."""
    assert TagMapping({}).apply(TAGS) == MappedTrack(
        text={
            "title": "Hyperballad",
            "artist": "Björk",
            "album": "Post",
            "album artist": "Björk Guðmundsdóttir",
            "genre": "Electronic",
            "composer": "Nellee Hooper",
            "comment": "Nice",
            "grouping": "Singles",
            "sort title": "Hyperballad, sorted",
            "sort artist": "Bjork",
            "sort album": "Post, sorted",
            "sort album artist": "Gudmundsdottir",
            "sort composer": "Hooper",
        },
        compilation=True,
        year=1995,
        track_number=2,
        track_total=11,
        disc_number=3,
        disc_total=4,
    )


@pytest.mark.parametrize("tag", ["artist", "album artist", "composer"])
def test_missing_tags_are_not_filled_from_others(tag: str) -> None:
    """%artist% would use any of these tags, but a field without a script should not."""
    track = TagMapping({}).apply({"filename": ["a"], tag: ["Björk"]})
    assert [field for field, text in track.text.items() if text] == ["title", tag]
    assert (track.year, track.track_number, track.disc_number) == (0, 0, 0)


def test_script_with_a_missing_tag() -> None:
    """A script prints ? for a missing tag, as foo_dop does, but a copied tag stays blank."""
    track = TagMapping({"composer": "%composer%", "genre": "[%genre%]"}).apply({})
    assert track.text["composer"] == "?"
    assert track.text["genre"] == ""
    assert track.text["comment"] == ""
    assert (track.compilation, track.year, track.track_number) == (False, 0, 0)


def test_scripts_replace_the_copied_tag() -> None:
    """A script decides its own field and leaves the others alone."""
    track = TagMapping({"album": "[$year(%date%): ]%album%"}).apply(TAGS)
    assert track.text["album"] == "1995: Post"
    assert track.text["title"] == "Hyperballad"


def test_untitled_file_gets_its_name() -> None:
    """A track without a title is named after its file."""
    assert TagMapping({}).apply({"filename": ["04 Duet"]}).text["title"] == "04 Duet"


@pytest.mark.parametrize(
    ("script", "expected"), [("1", True), ("2", True), ("0", False), ("", False), ("yes", False)]
)
def test_compilation_is_on_for_any_number_but_zero(script: str, expected: bool) -> None:
    """This is how foo_dop reads its compilation mapping."""
    assert TagMapping({"compilation": script}).apply(TAGS).compilation is expected


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ({"album artist": ["Various Artists"]}, True),
        ({"album artist": ["various artists"], "itunescompilation": ["0"]}, True),
        ({"album artist": ["Björk"], "itunescompilation": ["1"]}, True),
        ({"album artist": ["Björk"], "itunescompilation": ["0"]}, False),
        ({"album artist": ["Björk"]}, False),
        ({"artist": ["Various Artists"]}, False),
    ],
)
def test_default_compilation_rule(tags: dict[str, list[str]], expected: bool) -> None:
    """As in foo_dop, albums by Various Artists are compilations even without the tag."""
    assert TagMapping({}).apply(tags).compilation is expected


@pytest.mark.parametrize(
    ("value", "expected"), [("07", 7), (" 7", 7), ("A3", 0), ("-1", 0), ("9" * 30, 999_999_999)]
)
def test_odd_track_numbers(value: str, expected: int) -> None:
    """Numbers stay small enough for the iPod's database, and are never negative."""
    assert TagMapping({}).apply({"tracknumber": [value]}).track_number == expected


def test_mistakes_name_the_field() -> None:
    """An unknown field or a broken script says which field it is about."""
    with pytest.raises(MappingError, match=r"Unknown iPod field 'albun'.*album artist"):
        TagMapping({"albun": "%album%"})
    with pytest.raises(MappingError, match="script for album: This % is never closed"):
        TagMapping({"album": "%album"})
