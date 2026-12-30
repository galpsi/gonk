"""Find text in an iTunesDB file that libgpod would drop when it opens it.

The file is a tree of blocks. Each starts with a four-letter name and the length of its header, and
its children come right after the header. Text is in `mhod` blocks, which have no children.
"""

from collections.abc import Iterator
from struct import error as StructError
from struct import unpack_from

from gonk.gpod.errors import DatabaseError

CONTAINERS = {b"mhbd", b"mhsd", b"mhlt", b"mhit", b"mhlp", b"mhyp", b"mhip"}
TRACKS_AND_PLAYLISTS = {1, 2, 3}  # the kinds of mhsd to look in; libgpod makes the others anew
TEXT_KINDS = {1, 2, 3, 4, 5, 6, 8, 9, 12, 13, 14, *range(18, 25), *range(27, 32)}
CHAPTERS = 17
SMART_RULES = 51
UTF_8 = 2
TEXT_RULE = 0x01000000  # set in the action of a rule that compares text


def find_lost_text(data: bytes) -> list[str]:
    """Return the damaged texts that libgpod would drop, with `�` for each broken character.

    Raises `DatabaseError` if the file isn't built as expected, so that nothing goes unchecked.
    """
    try:
        return [
            "".join("�" if _is_broken(character) else character for character in text)
            for text, keeps_start in _read_texts(data)
            if _is_lost(text, keeps_start)
        ]
    except (StructError, ValueError) as error:
        raise DatabaseError("Could not check the text in the iPod database") from error


def _is_broken(character: str) -> bool:
    """Return whether this is half a character, or a byte that isn't UTF-8."""
    return "\ud800" <= character <= "\udfff"


def _is_lost(text: str, keeps_start: bool) -> bool:
    """Return whether libgpod would drop readable text.

    It drops all of a damaged text. With `keeps_start`, a text that was cut off in the middle of
    its last character only loses that character.
    """
    readable = "".join(character for character in text if not _is_broken(character))
    if readable == text:
        return False
    is_cut_off = text[:-1] == readable and text[-1] < "\udc00"
    return bool(readable) and not (keeps_start and is_cut_off)


def _read_texts(data: bytes) -> Iterator[tuple[str, bool]]:
    """Yield every text libgpod reads, and whether it keeps the start of one that is cut off."""
    position = 0
    while position < len(data):
        name = data[position : position + 4]
        header, total, kind = unpack_from("<3I", data, position + 4)
        if name == b"mhod":
            body = data[position + header : position + total]
            if kind in TEXT_KINDS:
                yield _read_tag_text(body), True
            elif kind == SMART_RULES:
                yield from ((text, False) for text in _read_rule_texts(body))
            elif kind == CHAPTERS:
                yield from ((text, False) for text in _read_chapter_titles(body))
        elif name not in CONTAINERS:
            raise ValueError(f"unknown block {name!r}")
        is_leaf = name == b"mhod" or (name == b"mhsd" and kind not in TRACKS_AND_PLAYLISTS)
        position += _checked_length(total if is_leaf else header)


def _read_tag_text(body: bytes) -> str:
    """Return the text of a track or playlist field."""
    encoding, length = unpack_from("<2I", body)
    raw = body[16 : 16 + length]
    if encoding == UTF_8:
        return raw.decode("utf-8", "surrogateescape").split("\0")[0]
    return _decode_utf_16(raw, "utf-16-le")


def _read_rule_texts(body: bytes) -> Iterator[str]:
    """Yield the texts that a smart playlist looks for."""
    (count,) = unpack_from(">I", body, 8)
    position = 136
    for _ in range(count):
        _, action = unpack_from(">2I", body, position)
        (length,) = unpack_from(">I", body, position + 52)
        if action & TEXT_RULE:
            yield _decode_utf_16(body[position + 56 : position + 56 + length], "utf-16-be")
        position += 56 + length


def _read_chapter_titles(body: bytes) -> Iterator[str]:
    """Yield the chapter titles of an audiobook."""
    position = 12
    while position < len(body):
        size, name = unpack_from(">I4s", body, position)
        if name == b"name":
            (length,) = unpack_from(">H", body, position + 20)
            yield _decode_utf_16(body[position + 22 : position + 22 + length * 2], "utf-16-be")
        position += 20 if name in {b"sean", b"chap"} else _checked_length(size)


def _decode_utf_16(raw: bytes, encoding: str) -> str:
    """Decode text up to the first zero, and keep the halves of broken characters."""
    even = raw[: len(raw) // 2 * 2]
    return even.decode(encoding, "surrogatepass").split("\0")[0]


def _checked_length(length: int) -> int:
    """Return the length of a block, which has to be long enough to get to the next one."""
    if length < 8:
        raise ValueError(f"block of {length} bytes")
    return length
