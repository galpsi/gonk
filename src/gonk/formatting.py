"""Format what the commands print.

Tags and file names can hold anything, so they all go through `printable`.
"""

import dataclasses
import math
import time
import unicodedata
from collections.abc import Iterable

from gonk.add import Added
from gonk.backup import Backup
from gonk.gpod import Track
from gonk.mapping import MappedTrack
from gonk.matching import Matches
from gonk.ops import Library
from gonk.remove import Found, Removed
from gonk.update import Updated, UpdatedSong

# How many songs or files to name when they are only mentioned in passing.
LONGEST_LIST = 10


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
        lines.append(f"Would add {count}, about {_megabytes(result.tracks)} MB:")
    for track in result.tracks:
        name = track.file_type.removesuffix(" audio file")
        note = f" (converted to {name})" if track in result.converted else ""
        lines.append(_track_line(track) + note)
    if result.playlist_files_not_kept:
        lines.append(_format_playlist_files_not_kept(result.playlist_files_not_kept))
    if result.not_recorded:
        lines.append(
            f"gonk couldn't remember the source files: {printable(result.not_recorded)}. "
            "gonk update will have to find these songs by their tags."
        )
    if not result.backup:
        lines.append("Nothing was changed.")
    return "\n".join(lines)


def format_found(found: Found, playlist_files_not_kept: list[str]) -> str:
    """Format the songs that `gonk rm` would remove."""
    lines = []
    if found.podcast_count:
        lines.append(f"Podcasts that match are left alone: {_track_count(found.podcast_count)}")
    if not found.songs:
        return "\n".join([*lines, "No songs match. Nothing was changed."])
    songs = found.songs.values()
    lines.append(f"Songs to remove: {_track_count(len(songs))}, about {_megabytes(songs)} MB")
    lines += [_track_line(song) for song in songs]
    if playlist_files_not_kept:
        lines.append(_format_playlist_files_not_kept(playlist_files_not_kept))
    return "\n".join(lines)


def format_removed(result: Removed, count: int) -> str:
    """Format what `gonk rm` did, after it removed `count` songs."""
    lines = [f"Removed {_track_count(count)}."]
    if result.backup:
        lines.append(f"The database from before is backed up as {printable(result.backup.name)}.")
    if result.files_left:
        lines.append(
            "These music files may still be on the iPod. It doesn't list them, but they take up "
            "space:"
        )
        lines += [f"  {printable(str(path))}" for path in result.files_left]
    return "\n".join(lines)


def format_updated(result: Updated, *, verbose: bool = False) -> str:
    """Format the songs whose tags changed, or would, as the text `gonk update` prints.

    The songs that weren't updated come last, where a long list of changes can't hide them.
    """
    has_changes = bool(result.songs or result.songs_with_new_sort_artist)
    lines = []
    if result.songs:
        action = "Updated" if result.backup else "Would update"
        lines.append(f"{action} {_track_count(len(result.songs))}:")
        for song in result.songs:
            lines += _format_updated_song(song)
    if result.songs_with_new_sort_artist:
        count = _track_count(len(result.songs_with_new_sort_artist))
        lines.append(f"New sort artist, so that the iPod doesn't list an artist twice: {count}")
        for song in result.songs_with_new_sort_artist:
            lines += _format_updated_song(song)
    if not has_changes:
        lines.append("No tags to change. The iPod was not changed.")
    lines += _format_songs_not_updated(result.matches, verbose)
    if result.not_recorded:
        lines.append(f"gonk can't use its record of source files: {printable(result.not_recorded)}")
    if result.playlist_files_not_kept:
        lines.append(_format_playlist_files_not_kept(result.playlist_files_not_kept))
    if has_changes and not result.backup:
        lines.append("Nothing was changed.")
    return "\n".join(lines)


def _format_songs_not_updated(matches: Matches, verbose: bool) -> list[str]:
    """Explain which songs weren't updated, and why.

    Songs without a file are only counted if others have one, because updating a single album
    leaves out the rest of the iPod.
    """
    lines = []
    if matches.unreadable:
        lines.append("Files that can't be read:")
        lines += _shorten_list([f"  {printable(error)}" for error in matches.unreadable], verbose)
    if matches.unclear:
        count = _track_count(len(matches.unclear))
        lines.append(f"Not updated, because more than one song or music file matches: {count}")
        lines += _shorten_list([_track_line(song) for song in matches.unclear], verbose)
    if matches.unmatched:
        count = _track_count(len(matches.unmatched))
        summary = f"Not updated, because gonk didn't find the music file: {count}"
        if matches.files and not verbose:
            return [*lines, f"{summary} (--verbose lists them)"]
        lines.append(summary)
        lines += _shorten_list([_track_line(song) for song in matches.unmatched], verbose)
        lines.append(
            "Give the folder that has their files. If they were added with another mapping that "
            "gonk doesn't know, also give its scripts, such as --old-map 'album=%date% %album%'."
        )
    return lines


def _shorten_list(lines: list[str], verbose: bool) -> list[str]:
    """Return the first lines of a list and how many more there are, or all if `verbose`."""
    if verbose or len(lines) <= LONGEST_LIST:
        return lines
    return [*lines[:LONGEST_LIST], f"  and {len(lines) - LONGEST_LIST} more (--verbose lists them)"]


def _format_updated_song(song: UpdatedSong) -> list[str]:
    """Format the tags of a song that changed, with the old and the new value."""
    lines = [_track_line(song.before)]
    for field in dataclasses.fields(Track):
        old_value, new_value = getattr(song.before, field.name), getattr(song.after, field.name)
        if old_value != new_value:
            name = field.name.replace("_", " ").capitalize()
            lines.append(f"    {name}: {_format_change(old_value, new_value)}")
    return lines


def _format_change(old_value: str | int, new_value: str | int) -> str:
    """Format the old and new value of a tag, in quotes if a space at an end would go unseen."""
    texts = [_format_tag(old_value), _format_tag(new_value)]
    if any(text != text.strip() for text in texts):
        texts = [f'"{text}"' for text in texts]
    return " → ".join(texts)


def _format_tag(value: str | int) -> str:
    """Format the value of a tag. The number 0 means that there is none."""
    if isinstance(value, bool):
        return "yes" if value else "no"
    return printable(str(value or "")) or "(empty)"


def _format_playlist_files_not_kept(names: list[str]) -> str:
    """Explain which on-the-go playlists a change doesn't keep."""
    return (
        f"On-the-go playlists that aren't kept on the iPod: {', '.join(names)}. "
        "They are probably old ones that it already has as normal playlists. "
        "The backup made before the change has them."
    )


def _megabytes(tracks: Iterable[Track]) -> int:
    """Return how much space tracks take, rounded up."""
    return math.ceil(sum(track.size_bytes for track in tracks) / 1_000_000)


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
