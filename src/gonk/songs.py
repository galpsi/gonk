"""What music files and the songs on an iPod have in common."""

import unicodedata


def comparable_text(text: str) -> str:
    """Return text without what may differ in the same song: case, and spaces at the ends.

    Scripts such as `%title% [(%track artist%)]` leave a space, which nobody can see on the iPod.
    Accents can be stored in two ways, so they are all stored in the same way here.
    """
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", text.strip()).casefold())
