"""What gonk needs to know about an iPod itself, apart from its library."""

import os
import re
from pathlib import Path


def read_ipod_ids(mountpoint: str | os.PathLike[str]) -> list[str]:
    """Return the IDs that no other iPod has, best first. The list is empty if there are none."""
    try:
        text = Path(mountpoint, "iPod_Control/Device/SysInfo").read_text(errors="replace")
    except OSError:
        return []
    # Only letters and digits are accepted, because an ID becomes a folder name.
    matches = [
        re.search(rf"^{name}:[ \t]*(\w+)", text, re.MULTILINE | re.ASCII)
        for name in ("FirewireGuid", "pszSerialNumber")
    ]
    return [match[1] for match in matches if match]
