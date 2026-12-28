"""Find the folders where gonk keeps its own files on this computer."""

import os
from pathlib import Path


def gonk_folder(variable: str, default: str) -> Path:
    """Return gonk's folder in the one that an XDG variable names, or in `default` in the home."""
    base = os.environ.get(variable, "")
    # The XDG specification says to ignore relative paths.
    return (Path(base) if os.path.isabs(base) else Path.home() / default) / "gonk"
