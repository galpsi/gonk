"""What gonk needs to know about an iPod itself, apart from its library."""

import re
from pathlib import Path

from gonk.types import StrPath

DEVICE_FOLDER = "iPod_Control/Device"

# These need nothing but iTunesDB. Later models also have artwork, and some need a checksum.
# The numbers are Itdb_IpodGeneration in itdb.h: 3rd gen, 4th gen, and both generations of Mini.
WRITABLE_GENERATIONS = {3, 4, 7, 8}

MAX_SAMPLE_RATE = 48000
MAX_CHANNELS = 2
MAX_BITS_PER_SAMPLE = 16
# From Apple's specifications for the Mini, https://support.apple.com/112317
MIN_AAC_KBPS = 16
MAX_AAC_KBPS = 320


def read_ipod_ids(mountpoint: StrPath) -> list[str]:
    """Return the IDs that no other iPod has, best first. The list is empty if there are none."""
    try:
        text = Path(mountpoint, DEVICE_FOLDER, "SysInfo").read_text(errors="replace")
    except OSError:
        return []
    # Only letters and digits are accepted, because an ID becomes a folder name.
    matches = [
        re.search(rf"^{name}:[ \t]*(\w+)", text, re.MULTILINE | re.ASCII)
        for name in ("FirewireGuid", "pszSerialNumber")
    ]
    return [match[1] for match in matches if match]
