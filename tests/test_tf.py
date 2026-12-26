"""Scripts and their expected output.

REFERENCE rows follow the Title Formatting Reference on the Hydrogenaudio wiki. CHOICE rows
cover what it leaves open, and are explained in docs/adr/0002-title-formatting-semantics.md.
"""

import re

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from gonk.tf import Script, TitleFormatError
from gonk.tf.functions import FUNCTIONS
from gonk.tf.parser import MAX_DEPTH

ALBUM = {
    "TITLE": ["Jóga"],
    "ARTIST": ["Björk"],
    "ALBUM": ["Homogenic"],
    "DATE": ["1997-09-22"],
    "TRACKNUMBER": ["2"],
    "RATING": ["4"],
}
COMPILATION = {
    "title": ["Big Time Sensuality"],
    "artist": ["Björk"],
    "album artist": ["Various Artists"],
    "album": ["Now 26"],
}
DUET = {"title": ["Duet"], "artist": ["He", "She", "They"], "comment": [""]}
GUEST = {"title": ["Duet"], "artist": ["Anna & Bo"], "album artist": ["Anna"]}
FEATURED = {"artist": ["Anna ft Bo"], "album artist": ["Anna"]}
LONGER_NAME = {"artist": ["Annabel & Bo"], "album artist": ["Anna"]}
UNTAGGED = {"filename": ["track01"]}

Row = tuple[str, dict[str, list[str]], str]

REFERENCE: list[Row] = [
    # Fields and fallbacks
    ("%album artist% - %album%", ALBUM, "Björk - Homogenic"),
    ("%album artist% - %album%", COMPILATION, "Various Artists - Now 26"),
    ("[%track artist% - ]%title%", ALBUM, "Jóga"),
    ("[%track artist% - ]%title%", COMPILATION, "Björk - Big Time Sensuality"),
    ("[%track artist% - ]%title%", UNTAGGED, "track01"),
    ("%ArTiSt%", ALBUM, "Björk"),
    ("%artist%", {"album artist": ["A"], "composer": ["C"]}, "A"),
    ("%artist%", {"composer": ["C"], "performer": ["P"]}, "C"),
    ("%album artist%", {"performer": ["P"]}, "P"),
    ("%album%", {"venue": ["Royal Albert Hall"]}, "Royal Albert Hall"),
    ("%tracknumber%", ALBUM, "02"),
    ("%tracknumber%", {"tracknumber": ["006"]}, "006"),
    ("%tracknumber%", {"tracknumber": ["A3"]}, "A3"),
    ("[%tracknumber%]", UNTAGGED, ""),
    ("%track number%", ALBUM, "2"),
    # Syntax
    ("a[ (%title%)]", ALBUM, "a (Jóga)"),
    ("a[ (%title%)]", COMPILATION | {"title": []}, "a"),
    ("[plain text]", ALBUM, ""),
    ("'%title%'", ALBUM, "%title%"),
    ("['(%title%)']", ALBUM, ""),
    ("'['%title%']'", ALBUM, "[Jóga]"),
    ("Don''t", ALBUM, "Don't"),
    ("// a comment\n%title%\r\n// another\n!", ALBUM, "Jóga!"),
    ("http://%title%", ALBUM, "http://Jóga"),
    # Conditions
    ("$if(%title%,yes,no)", ALBUM, "yes"),
    ("$if(0,yes,no)", ALBUM, "no"),
    ("$if(%genre%,yes)", ALBUM, ""),
    ("$if2(%genre%,none)", ALBUM, "none"),
    ("$if2(%title%,none)", ALBUM, "Jóga"),
    ("$if3(%genre%,%composer%,%title%,none)", ALBUM, "Jóga"),
    ("$if3(%genre%,%composer%,none)", ALBUM, "none"),
    ("$ifequal(%rating%,4,yes,no)", ALBUM, "yes"),
    ("$ifgreater(%rating%,4,yes,no)", ALBUM, "no"),
    ("$iflonger(%title%,3,yes,no)", ALBUM, "yes"),
    ("$iflonger(%title%,4,yes,no)", ALBUM, "no"),
    ("$if($and(%title%,%genre%),yes,no)", ALBUM, "no"),
    ("$if($or(%title%,%genre%),yes,no)", ALBUM, "yes"),
    ("$if($not(%genre%),yes,no)", ALBUM, "yes"),
    ("$if($strcmp(%title%,jóga),yes,no)", ALBUM, "no"),
    ("$if($stricmp(%title%,JÓGA),yes,no)", ALBUM, "yes"),
    # Tags
    ("$meta(artist)", DUET, "He, She, They"),
    ("$meta(artist,1)", DUET, "She"),
    ("$meta_sep(artist,' + ')", DUET, "He + She + They"),
    ("$meta_sep(artist,', ',', and ')", DUET, "He, She, and They"),
    ("$meta_test(artist,title)", DUET, "1"),
    ("[$meta_test(artist,genre)]", DUET, ""),
    # Text
    ("$left('abc123',3)", {}, "abc"),
    ("$left('abc123',0)", {}, ""),
    ("$left('abc123',-1)", {}, "abc123"),
    ("$cut('abc123',3)", {}, "abc"),
    ("$right(abc123,2)", {}, "23"),
    ("$pad(ab,4)!", {}, "ab  !"),
    ("$pad(ab,4,.)", {}, "ab.."),
    ("$pad(abcd,2)", {}, "abcd"),
    ("$num(123,5)", {}, "00123"),
    ("$num(-123,5)", {}, "-0123"),
    ("$num(4.8,5)", {}, "00004"),
    ("$num(A1,5)", {}, "00000"),
    ("$trim(  a b  )!", {}, "a b!"),
    ("$lower(ÁB)", {}, "áb"),
    ("$upper(áb)", {}, "ÁB"),
    ("$caps(the BIG time)", {}, "The Big Time"),
    ("$len(Jóga)", {}, "4"),
    ("$replace(ab,a,b,b,c)", {}, "bc"),
    ("$replace($replace(ab,a,b),b,c)", {}, "cc"),
    # Numbers
    ("$add(1,2,3)", {}, "6"),
    ("$add(c3po,4.8)", {}, "4"),
    ("$add(-12,0)", {}, "-12"),
    ("$add(- 12,0)", {}, "0"),
    ("[$add(%rating%,1)]", ALBUM, "5"),
    ("[$add(%rating%,1)]", UNTAGGED, ""),
    ("$sub(3,5)", {}, "-2"),
    ("$sub(9,1,1)", {}, "7"),
    ("$mul(3,-5)", {}, "-15"),
    ("$mul(2,3,4)", {}, "24"),
    ("$div(7,2)", {}, "3"),
    ("$div(-7,2)", {}, "-4"),
    ("$div(7,0)", {}, "7"),
    ("$div(100,5,2)", {}, "10"),
    ("$mod(7,3)", {}, "1"),
    ("$mod(-7,3)", {}, "-1"),
    ("$mod(7,0)", {}, "7"),
    ("$mod(17,10,4)", {}, "3"),
    ("$min(3,1,2)", {}, "1"),
    ("$max(3,1,2)", {}, "3"),
    # Dates and paths
    ("$year(%date%)", ALBUM, "1997"),
    (r"$directory('D:\music\jazz\filename.mp3')", {}, "jazz"),
    (r"$directory('D:\music\jazz\filename.mp3',2)", {}, "music"),
]

CHOICE: list[Row] = [
    ("%genre%", ALBUM, "?"),
    ("%album%", UNTAGGED, "?"),
    ("%year%: %album%", ALBUM, "?: Homogenic"),
    ("$meta(genre)", ALBUM, "?"),
    ("[$meta(genre)]", ALBUM, ""),
    ("$meta(artist,3)", DUET, "?"),
    ("$meta_sep(genre,/)", DUET, "?"),
    ("%artist%", DUET, "He, She, They"),
    ("%title%[ (%comment%)]", DUET, "Duet"),
    ("%year%", ALBUM, "?"),
    ("$year(%genre%)", ALBUM, ""),
    ("%title%[ (%track artist%)]", GUEST, "Duet (Bo)"),
    ("%track artist%", FEATURED, "Anna ft Bo"),
    ("%track artist%", LONGER_NAME, "Annabel & Bo"),
    ("$UPPER(a)", {}, "A"),
    ("a,(b)", {}, "a,(b)"),
    ("$if(%title%,[%title%, (live)],no)", ALBUM, "Jóga, (live)"),
    ("'a\nb'", {}, "ab"),
    ("[$if2(%genre%,none)]", ALBUM, ""),
    ("$strcmp(a,a)", {}, ""),
    ("$right(abc123,0)", {}, ""),
    ("$right(abc123,-1)", {}, "abc123"),
    ("$pad(ab,4,)!", {}, "ab  !"),
    ("$caps(AC/DC)", {}, "Ac/dc"),
    ("$replace(ab,,x)", {}, "ab"),
    ("[$upper(%title%)]", ALBUM, "JÓGA"),
    ("[$upper(a)]", {}, ""),
    ("$year(19970922)", {}, "1997"),
    ("$year(12345)", {}, ""),
    ("$year(unknown)", {}, ""),
    ("%title%[ ($year(%comment%))]", DUET | {"comment": ["unknown"]}, "Duet"),
    ("%title%[ ($directory(%title%))]", ALBUM, "Jóga"),
    ("%artist%", {"Artist": ["A"], "ARTIST": ["B"]}, "A, B"),
    ("$directory(/music/a.mp3,5)", {}, ""),
    ("$filename(/music/a.b.mp3)", {}, "a.b"),
    ("$filename(.hidden)", {}, ".hidden"),
    ("$add(9999999999999999999999,0)", {}, "1000000000000000000"),
    ("$mul(" + ",".join(["9" * 18] * 900) + ")", {}, "1000000000000000000"),
    ("$len($pad(a,999999999999))", {}, "1000"),
]

MISTAKES = [
    ("a%title", "This % is never closed (character 2)"),
    ("'abc", "This ' is never closed (character 1)"),
    ("[%title%", "This [ is never closed (character 1)"),
    ("a]", "There is no [ before this ] (character 2)"),
    ("100%%", "To print a percent sign, write '%' (character 4)"),
    ("$5", "$ must be followed by a function name and ("),
    ("a$shout(b)", "Unknown function $shout (character 2)"),
    ("$upper(a", "This function's ( is never closed (character 1)"),
    ("$upper(a,b)", "$upper can't take 2 argument(s) (character 1)"),
    ("$sub(1)", "$sub can't take 1 argument(s) (character 1)"),
    ("$and()", "$and can't take 0 argument(s) (character 1)"),
    ("$replace(a,b,c,d)", "$replace can't take 4 argument(s) (character 1)"),
    ("$upper(a (live))", "Put parentheses inside a function in quotes, like '(' (character 10)"),
    ("[" * 1000, f"The script is nested too deeply (character {MAX_DEPTH + 1})"),
    ("$upper(" * 1000, "The script is nested too deeply"),
]


@pytest.mark.parametrize(("source", "fields", "expected"), REFERENCE + CHOICE)
def test_output(source: str, fields: dict[str, list[str]], expected: str) -> None:
    """A script gives the expected text for a track."""
    assert Script(source).format(fields) == expected


@pytest.mark.parametrize(("source", "message"), MISTAKES)
def test_mistakes_are_explained(source: str, message: str) -> None:
    """A script with a mistake is rejected, with what is wrong and where."""
    with pytest.raises(TitleFormatError, match=re.escape(message)):
        Script(source)


def test_error_has_the_position() -> None:
    """The position can be used to point at the mistake in an editor."""
    with pytest.raises(TitleFormatError) as error:
        Script("ab%title")
    assert error.value.position == 2


def test_every_function_has_a_row() -> None:
    """A function can't be added without a row in one of the tables."""
    scripts = " ".join(source for source, _, _ in REFERENCE + CHOICE)
    assert set(re.findall(r"\$([a-z0-9_]+)\(", scripts)) == set(FUNCTIONS)


def test_deepest_allowed_script_runs() -> None:
    """A script at the nesting limit still fits within Python's recursion limit."""
    depth = MAX_DEPTH - 1
    assert Script("$upper(" * depth + "a" + ")" * depth).format({}) == "A"


PIECES = [f"${name}(" for name in FUNCTIONS] + [
    *["%title%", "%genre%", "%artist%", "%", "'", "[", "]", "$", "(", ")", ","],
    *["\n", "//", "a", "ß", "-", "12", "9" * 5000],
]


@given(st.text() | st.lists(st.sampled_from(PIECES), max_size=40).map("".join))
@example("[" * 100_000)
def test_any_text_runs_or_is_rejected(source: str) -> None:
    """No script can crash the engine with anything but its own exception."""
    try:
        script = Script(source)
    except TitleFormatError:
        return
    assert isinstance(script.format(DUET), str)


@given(st.sampled_from(sorted(FUNCTIONS)), st.lists(st.text(), min_size=1, max_size=5))
def test_functions_accept_any_tag(name: str, values: list[str]) -> None:
    """No tag can make a function fail, whatever text it holds."""
    fields = {f"tag{number}": [value] for number, value in enumerate(values)}
    args = ",".join(f"%{tag}%" for tag in fields)
    if len(values) in FUNCTIONS[name].arg_counts:
        assert isinstance(Script(f"${name}({args})").format(fields), str)
