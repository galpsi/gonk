"""Format what the commands print.

Tags and file names can hold anything, so they all go through `printable`.
"""

import math
import time
import unicodedata

from gonk.add import Added
from gonk.backup import Backup
from gonk.gpod import Track
from gonk.mapping import MappedTrack
from gonk.ops import Library


def format_library(library: Library) -> str:
    """Format a library as the text `gonk ls` prints."""
    lines = [printable(library.ipod_name) or "Unnamed iPod", "", "Playlists:"]
    for playlist in library.playlists:
        note = " (whole library)" if playlist.is_master else ""
        name = printable(playlist.name) or "Unnamed playlist"
        lines.append(f"  {name}: {_track_count(len(playlist.tracks))}{note}")

    lines.append("")
    if not library.tracks:
        lines.append("No tracks")
        return "\n".join(lines)
    lines.append(f"{_track_count(len(library.tracks))}:")
    lines += [_track_line(track) for track in library.tracks]
    return "\n".join(lines)


def format_preview(path: str, track: MappedTrack) -> str:
    """Format a track as the text `gonk preview` prints."""
    values = {
        **{field: printable(text) for field, text in track.text.items()},
        "compilation": "yes" if track.compilation else "no",
        "year": str(track.year or ""),
        "track": _number_of_total(track.track_number, track.track_total),
        "disc": _number_of_total(track.disc_number, track.disc_total),
    }
    width = max(len(field) for field in values) + 1
    lines = [f"  {field + ':':{width}} {value or '(empty)'}" for field, value in values.items()]
    return "\n".join([printable(path), *lines])


def format_added(result: Added) -> str:
    """Format the songs that were added, or would be, as the text `gonk add` prints."""
    lines = [f"Already on the iPod: {printable(source)}" for source in result.skipped]
    lines += [
        f"Listed on the iPod, but its music file is missing: {printable(source)}"
        for source in result.missing
    ]
    if not result.tracks:
        return "\n".join([*lines, "Nothing was changed."])
    count = _track_count(len(result.tracks))
    if result.backup:
        lines.append(f"Added {count}:")
    else:
        size = math.ceil(sum(track.size_bytes for track in result.tracks) / 1_000_000)
        lines.append(f"Would add {count}, about {size} MB:")
    for track in result.tracks:
        name = track.file_type.removesuffix(" audio file")
        note = f" (converted to {name})" if track in result.converted else ""
        lines.append(_track_line(track) + note)
    if result.left_out:
        lines.append(
            f"On-the-go playlists that aren't kept on the iPod: {', '.join(result.left_out)}. "
            "They are probably old ones that it already has as normal playlists. "
            "The backup made before the change has them."
        )
    if not result.backup:
        lines.append("Nothing was changed.")
    return "\n".join(lines)


def format_backups(backups: list[Backup]) -> str:
    """Format backups as the text `gonk restore --list` prints."""
    if not backups:
        return "There are no backups of this iPod."
    lines = []
    for backup in backups:
        created = time.strftime("%Y-%m-%d %H:%M", time.localtime(backup.created))
        note = " (automatic, from before a change)" if backup.is_automatic else ""
        lines.append(f"{printable(backup.name)}  made {created}{note}")
    return "\n".join(lines)


def _track_line(track: Track) -> str:
    """Format a track as one line of a list."""
    artist = printable(track.artist) or "Unknown artist"
    album = printable(track.album) or "Unknown album"
    title = printable(track.title) or "Untitled"
    return f"  {artist} - {album} - {title}"


def _track_count(count: int) -> str:
    """Format a number of tracks, such as "1 track" or "2 tracks"."""
    return f"{count} track" if count == 1 else f"{count} tracks"


def _number_of_total(number: int, total: int) -> str:
    """Format a track or disc number, such as "2", "2 of 10" or "? of 10"."""
    if total:
        return f"{number or '?'} of {total}"
    return str(number or "")


def printable(text: str) -> str:
    """Replace control characters, which could split a line or send commands to the terminal."""
    return "".join("\ufffd" if unicodedata.category(char) == "Cc" else char for char in text)
