"""Types that many modules need, and that belong to none of them."""

import os
from collections.abc import Callable

StrPath = str | os.PathLike[str]
# Called with how many files are done, and how many there are.
Progress = Callable[[int, int], None]
