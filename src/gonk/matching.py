"""Find the music file that each song on an iPod came from.

A wrong match would give a song the tags of another one, so a song is left out if it has no matching
file, or several that would give it different tags.
"""

import os
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from gonk.audio import AudioError, read_audio
from gonk.convert import ConvertError, read_original
from gonk.errors import GonkError
from gonk.gpod import TAG_FIELDS, Track
from gonk.mapping import TagMapping
from gonk.songs import comparable_name, is_same_song, tags_for_ipod
from gonk.source_record import Source
from gonk.tags import TagError, Tags, read_tags
from gonk.types import Progress

MUSIC_SUFFIXES = (".flac", ".mp3", ".m4a", ".ogg", ".oga", ".opus")

# Some MP3s don't say how long they are, so tags at their end count as a little more music.
SAME_RECORDED_LENGTH_MS = 100


class MatchError(GonkError):
    """The music files couldn't be listed."""


@dataclass(frozen=True)
class SongFile:
    """A music file. `size_bytes` is None if the iPod has a converted copy, of another size."""

    path: str
    tags: Tags
    length_ms: int
    size_bytes: int | None


@dataclass(frozen=True)
class Matches:
    """The result of matching.

    - `files`: the music file of each song that has one, by `dbid`.
    - `unclear`: songs that match files with different tags, or share a file with a different song.
    - `unmatched`: songs that no file was found for.
    - `unreadable`: what is wrong with each given file that couldn't be read.
    """

    files: dict[int, SongFile]
    unclear: list[Track]
    unmatched: list[Track]
    unreadable: list[str]


def list_music_files(paths: Iterable[str]) -> list[str]:
    """Return music files, and those in folders and the folders inside them.

    Hidden files and folders inside a folder are left out.
    Raises `MatchError` if there is no such file or folder, or if a folder can't be read.
    """
    files: list[str] = []
    visited_folders: set[str] = set()
    for path in paths:
        if not os.path.isdir(path):
            if not os.path.exists(path):
                raise MatchError(f"{path}: There is no such file or folder")
            files.append(path)
            continue
        for folder, subfolders, file_names in os.walk(
            path, onerror=_raise_match_error, followlinks=True
        ):
            # A link can lead back to a folder that it is in, which would never end.
            if os.path.realpath(folder) in visited_folders:
                subfolders.clear()
                continue
            visited_folders.add(os.path.realpath(folder))
            # Hidden folders can have deleted songs or older copies, such as .Trash-1000.
            subfolders[:] = sorted(name for name in subfolders if not _is_hidden(name))
            # macOS puts files such as ._song.mp3 next to the real ones.
            files += [
                os.path.join(folder, name)
                for name in sorted(file_names)
                if name.lower().endswith(MUSIC_SUFFIXES) and not _is_hidden(name)
            ]
    return files


def match_songs(
    songs: Mapping[int, Track],
    recorded_sources: Mapping[int, Source],
    paths: Iterable[str],
    mappings: Collection[TagMapping],
    progress: Progress | None = None,
) -> Matches:
    """Find the music file of each song, by `dbid`.

    `paths` are the files that the user gave, and `recorded_sources` has the file that each song
    came from last time. The first of these that works is used for a song:

    1. Its recorded file, if the user gave that file.
    2. The given file whose tags match the song. Each of the `mappings` is tried, because the song
       may have been added with any of them. If several files match, they must give the same tags.
    3. Its recorded file, even though the user didn't give it.

    `progress` is called after reading each file.
    """
    sources = {song_id: source for song_id, source in recorded_sources.items() if song_id in songs}
    # The same file can be given in several ways, such as through a link.
    given_paths = {os.path.realpath(path): path for path in paths}
    recorded_paths = {os.path.realpath(source.path): source.path for source in sources.values()}
    files_by_path, errors = _read_music_files({**recorded_paths, **given_paths}, progress)
    trusted_paths = _find_trusted_paths(sources, files_by_path)

    # Step 1: these songs need no comparison.
    settled_ids = {song_id for song_id, path in trusted_paths.items() if path in given_paths}

    # Step 2: compare the other songs with the given files that don't belong to a song yet.
    songs_to_compare = {
        song_id: song for song_id, song in songs.items() if song_id not in settled_ids
    }
    paths_in_use = set(trusted_paths.values())
    files_to_compare = [
        files_by_path[path]
        for path in given_paths
        if path in files_by_path and path not in paths_in_use
    ]
    files_from_tags, unclear_ids = _match_by_tags(songs_to_compare, files_to_compare, mappings)

    # Step 3: use the record for the rest. A file from step 2 wins, as it can be a newer copy.
    files_from_record = {song_id: files_by_path[path] for song_id, path in trusted_paths.items()}
    found_files = {**files_from_record, **files_from_tags}

    songs_without_file = {
        song_id: song for song_id, song in songs.items() if song_id not in found_files
    }
    return Matches(
        files=found_files,
        unclear=[song for song_id, song in songs_without_file.items() if song_id in unclear_ids],
        unmatched=[
            song for song_id, song in songs_without_file.items() if song_id not in unclear_ids
        ],
        unreadable=[error for path, error in errors.items() if path in given_paths],
    )


def _find_trusted_paths(
    sources: Mapping[int, Source], files_by_path: Mapping[str, SongFile]
) -> dict[int, str]:
    """Return the real path of each song's recorded file, if it still has the same music.

    Another song can be saved under the same name, which its length shows.
    """
    trusted_paths = {}
    for song_id, source in sources.items():
        real_path = os.path.realpath(source.path)
        file = files_by_path.get(real_path)
        if file and abs(file.length_ms - source.length_ms) <= SAME_RECORDED_LENGTH_MS:
            trusted_paths[song_id] = real_path
    return trusted_paths


def _is_hidden(name: str) -> bool:
    """Return whether a file or folder is hidden. `...And Justice for All` is an album."""
    return name.startswith(".") and not name.startswith("..")


def _raise_match_error(error: OSError) -> None:
    """Stop at a folder that can't be read. `os.walk` would skip it without saying so."""
    raise MatchError(f"{error.filename}: {error.strerror}") from error


def _read_music_files(
    paths: Mapping[str, str], progress: Progress | None
) -> tuple[dict[str, SongFile], dict[str, str]]:
    """Read music files. Returns them, and the errors of those that can't be read, by real path."""
    files: dict[str, SongFile] = {}
    errors: dict[str, str] = {}
    for files_done, (real_path, path) in enumerate(paths.items(), start=1):
        try:
            files[real_path] = _read_music_file(path)
        except (TagError, AudioError, ConvertError) as error:
            errors[real_path] = f"{path}: {error}"
        if progress:
            progress(files_done, len(paths))
    return files, errors


def _read_music_file(path: str) -> SongFile:
    """Read a music file."""
    tags = read_tags(path)
    if original := read_original(path):
        return SongFile(path, tags, original.length_ms, None)
    audio = read_audio(path)
    return SongFile(path, tags, audio.length_ms, audio.size_bytes)


def _match_by_tags(
    songs: Mapping[int, Track], files: Iterable[SongFile], mappings: Collection[TagMapping]
) -> tuple[dict[int, SongFile], set[int]]:
    """Compare songs with files. Returns the file of each song, and the songs that are unclear."""
    # Comparing every song with every file would take very long.
    song_ids_by_name: dict[tuple[str, str, str], list[int]] = defaultdict(list)
    for song_id, song in songs.items():
        name = comparable_name(song.title, song.artist, song.album)
        song_ids_by_name[name].append(song_id)

    files_by_song_id: dict[int, list[SongFile]] = defaultdict(list)
    matched_ids: set[int] = set()
    conflicting_ids: set[int] = set()
    for file in files:
        matching_songs: dict[int, Track] = {}
        for mapping in mappings:
            tags = tags_for_ipod(mapping, file.tags)
            name = comparable_name(tags["title"], tags["artist"], tags["album"])
            for song_id in song_ids_by_name.get(name, []):
                if _song_fits_file(songs[song_id], file, tags):
                    matching_songs[song_id] = songs[song_id]
        matched_ids |= matching_songs.keys()
        if _songs_have_same_tags(matching_songs.values()):
            for song_id in _closest_songs(matching_songs, file):
                files_by_song_id[song_id].append(file)
        else:
            conflicting_ids |= matching_songs.keys()

    file_by_song_id = {
        song_id: _closest_file(songs[song_id], matching_files)
        for song_id, matching_files in files_by_song_id.items()
        if song_id not in conflicting_ids and _files_give_same_tags(matching_files, mappings)
    }
    return file_by_song_id, matched_ids - file_by_song_id.keys()


def _songs_have_same_tags(songs: Iterable[Track]) -> bool:
    """Return whether songs have the same tags on the iPod."""
    return len({tuple(getattr(song, name) for name in TAG_FIELDS) for song in songs}) == 1


def _files_give_same_tags(files: list[SongFile], mappings: Collection[TagMapping]) -> bool:
    """Return whether it doesn't matter for a song's tags which of these files it gets."""
    return all(
        tags_for_ipod(mapping, file.tags) == tags_for_ipod(mapping, files[0].tags)
        for mapping in mappings
        for file in files[1:]
    )


def _closest_songs(songs: Mapping[int, Track], file: SongFile) -> list[int]:
    """Return the songs that are closest to a file in length. Copies of a song are equally close.

    Different songs can have the same tags by mistake. If the tags are corrected later, each song
    should get those of its own file.
    """
    differences = {song_id: abs(song.length_ms - file.length_ms) for song_id, song in songs.items()}
    furthest = min(differences.values()) + SAME_RECORDED_LENGTH_MS
    return [song_id for song_id, difference in differences.items() if difference <= furthest]


def _closest_file(song: Track, files: list[SongFile]) -> SongFile:
    """Return the file that is closest to a song in length, and then in size."""
    return min(
        files,
        key=lambda file: (
            abs(file.length_ms - song.length_ms),
            abs((file.size_bytes or 0) - song.size_bytes),
        ),
    )


def _song_fits_file(song: Track, file: SongFile, tags: dict[str, Any]) -> bool:
    """Return whether a song could be this file with these tags."""
    # The details that aren't replaced don't matter here.
    expected_song = replace(song, **tags, length_ms=file.length_ms, size_bytes=file.size_bytes or 0)
    return is_same_song(expected_song, song, size_is_known=file.size_bytes is not None)
