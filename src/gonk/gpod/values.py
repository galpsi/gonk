"""Copy values out of libgpod's C structures."""

from collections.abc import Iterator
from ctypes import string_at
from typing import Any


def list_addresses(node: Any) -> Iterator[int]:
    """Yield the data pointer of each node in a GList. An empty GList is NULL."""
    while node:
        yield node.contents.data
        node = node.contents.next


def copy_text(address: int | None) -> str:
    """Copy a C string. Invalid UTF-8 is replaced so one bad tag can't hide the library."""
    if not address:
        return ""
    return string_at(address).decode("utf-8", errors="replace")
