"""Format what the commands print.

Tags and file names can hold anything, so they all go through `printable`.
"""

import dataclasses
import math
import time
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable

from gonk.add import Added
from gonk.backup import Backup
from gonk.gpod import Playlist, Track
from gonk.mapping import MappedTrack
from gonk.matching import Matches
from gonk.ops import Library
from gonk.playlist import AddedToPlaylist, PlaylistContents
from gonk.remove import Found, Removed
from gonk.update import Updated, UpdatedSong

# How many songs or files to name when they are only mentioned in passing.
LONGEST_LIST = 10


def format_library(library: Library) -> str:
    """Format a library as the text `gonk ls` prints."""
    lines = [printable(library.ipod_name) or "Unnamed iPod", "", "Playlists:"]
    for playlist in library.playlists:
        note = " (whole library)" if playlist.is_master else ""
        lines.append(f"  {_playlist_name_and_size(playlist)}{note}")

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
    """Format the songs that `gonk rm` would remove, or say that no songs match."""
    lines = _format_podcasts_found(found)
    if not found.songs:
        return "\n".join([*lines, "No songs match. Nothing was changed."])
    songs = found.songs.values()
    lines.append(f"Songs to remove: {_track_count(len(songs))}, about {_megabytes(songs)} MB")
    lines += [_track_line(song) for song in songs]
    if playlist_files_not_kept:
        lines.append(_format_playlist_files_not_kept(playlist_files_not_kept))
    return "\n".join(lines)


def _format_podcasts_found(found: Found) -> list[str]:
    """Say how many podcasts match a search, because they are left alone."""
    if not found.podcast_count:
        return []
    return [f"Podcasts that match are left alone: {_track_count(found.podcast_count)}"]


def format_playlists(library: Library) -> str:
    """Format the playlists as `gonk playlist ls` lists them, without the library playlist."""
    lines = [_playlist_line(playlist) for playlist in library.playlists if not playlist.is_master]
    return "\n".join(lines or ["No playlists"])


def format_playlist_songs(playlists: list[PlaylistContents]) -> str:
    """Format playlists and their songs as `gonk playlist ls` prints them for a name."""
    lines = []
    for contents in playlists:
        lines.append(_playlist_line(contents.playlist))
        number_width = len(str(len(contents.songs)))
        for number, song in enumerate(contents.songs, start=1):
            lines.append(f"  {number:{number_width}}. {_track_name(song)}")
    return "\n".join(lines)


def _playlist_line(playlist: Playlist) -> str:
    """Format the name and size of a playlist, and its kind if it isn't a normal one."""
    line = _playlist_name_and_size(playlist)
    if playlist.is_smart:
        line += " (smart playlist)"
    if playlist.is_podcast:
        line += " (podcasts)"
    return line


def _playlist_name_and_size(playlist: Playlist) -> str:
    """Format the name of a playlist and its number of tracks."""
    name = printable(playlist.name) or "Unnamed playlist"
    return f"{name}: {_track_count(len(playlist.track_ids))}"


def format_added_to_playlist(found: Found, result: AddedToPlaylist) -> str:
    """Format the songs that `gonk playlist add` added to a playlist, or would add."""
    lines = _format_podcasts_found(found)
    if result.already_there_count:
        lines.append(f"Already in the playlist: {_track_count(result.already_there_count)}")
    if not result.songs:
        return "\n".join([*lines, "Nothing was changed."])
    playlist = f'the playlist "{printable(result.playlist_name)}"'
    count = _track_count(len(result.songs))
    if result.is_new_playlist and result.backup:
        lines.append(f"Created {playlist} and added {count}:")
    elif result.is_new_playlist:
        lines.append(f"Would create {playlist} and add {count}:")
    elif result.backup:
        lines.append(f"Added {count} to {playlist}:")
    else:
        lines.append(f"Would add {count} to {playlist}:")
    lines += [_track_line(song) for song in result.songs]
    if result.playlist_files_not_kept:
        lines.append(_format_playlist_files_not_kept(result.playlist_files_not_kept))
    if not result.backup:
        lines.append("Nothing was changed.")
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
    """Format what `gonk update` did, or would do. With `verbose`, every song is listed."""
    changed_songs = [*result.songs, *result.songs_with_new_sort_artist]
    lines = _format_update_summary(result)
    lines += _format_grouped_changes(changed_songs, verbose)
    if verbose and changed_songs:
        lines.append("Changes by song:")
        for song in changed_songs:
            lines += _format_updated_song(song)
    lines += _format_matching_problems(result.matches, verbose)
    if not verbose and (changed_songs or result.matches.unmatched):
        lines.append("--verbose lists every song.")
    if result.not_recorded:
        lines.append(f"gonk can't use its record of source files: {printable(result.not_recorded)}")
    if result.playlist_files_not_kept:
        lines.append(_format_playlist_files_not_kept(result.playlist_files_not_kept))
    if changed_songs and not result.backup:
        lines.append("Nothing was changed.")
    return "\n".join(lines)


def _format_update_summary(result: Updated) -> list[str]:
    """Count what happened to the songs on the iPod. Each song is only counted once."""
    with_new_sort_artist = {song.before for song in result.songs_with_new_sort_artist}
    unclear = [song for song in result.matches.unclear if song not in with_new_sort_artist]
    unmatched = [song for song in result.matches.unmatched if song not in with_new_sort_artist]
    changed = {
        "all tags, from their music files": len(result.songs),
        "only the sort artist, so that the iPod doesn't list an artist twice": len(
            result.songs_with_new_sort_artist
        ),
    }
    not_changed = {
        "nothing to change": len(result.matches.files) - len(result.songs),
        "more than one song or music file matches": len(unclear),
        "music file not found": len(unmatched),
    }
    changed_count = sum(changed.values())
    total = _track_count(changed_count + sum(not_changed.values()))
    action = "Updated" if result.backup else "Would update"
    lines = ["No tags to change. The iPod was not changed."]
    if changed_count:
        lines = [f"{action} {changed_count} of {total}:", *_format_counts(changed)]
    if any(not_changed.values()):
        lines += ["Not updated:", *_format_counts(not_changed)]
    return lines


def _format_grouped_changes(songs: list[UpdatedSong], verbose: bool) -> list[str]:
    """List the changes to each tag, the most common first, and how many songs have each one."""
    counts_by_tag: dict[str, Counter[str]] = defaultdict(Counter)
    for song in songs:
        for tag, change in _list_changes(song).items():
            counts_by_tag[tag][change] += 1
    lines = []
    for tag, counts in counts_by_tag.items():
        lines.append(f"{tag}:")
        lines += _shorten_list(_format_counts(dict(counts.most_common())), verbose)
    return lines


def _format_counts(counts: dict[str, int]) -> list[str]:
    """Format numbers in a column, each with what it counts. Zeros are left out."""
    return [f"{count:6}  {text}" for text, count in counts.items() if count]


def _format_matching_problems(matches: Matches, verbose: bool) -> list[str]:
    """Name the files that can't be read, and the songs without a music file.

    Songs that no file was found for are only named if that is so for all of them, because
    updating a single album leaves out the rest of the iPod.
    """
    lines = []
    if matches.unreadable:
        lines.append("Files that can't be read:")
        errors = [f"  {printable(error)}" for error in matches.unreadable]
        lines += _shorten_list(errors, verbose)
    if matches.unclear:
        lines.append("More than one song or music file matches:")
        lines += _shorten_list([_track_line(song) for song in matches.unclear], verbose)
    if matches.unmatched and (verbose or not matches.files):
        lines.append("Music file not found:")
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
    """Format a song and the changes to its tags."""
    changes = [f"    {tag}: {change}" for tag, change in _list_changes(song).items()]
    return [_track_line(song.before), *changes]


def _list_changes(song: UpdatedSong) -> dict[str, str]:
    """Return the changes to a song, such as "? → Björk", by the name of the tag."""
    changes = {}
    for field in dataclasses.fields(Track):
        old_value, new_value = getattr(song.before, field.name), getattr(song.after, field.name)
        if old_value != new_value:
            tag = field.name.replace("_", " ").capitalize()
            changes[tag] = _format_change(old_value, new_value)
    return changes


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
    return f"  {_track_name(track)}"


def _track_name(track: Track) -> str:
    """Format the artist, album and title of a track."""
    artist = printable(track.artist) or "Unknown artist"
    album = printable(track.album) or "Unknown album"
    title = printable(track.title) or "Untitled"
    return f"{artist} - {album} - {title}"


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
