"""Add music to an iPod: convert and copy the files, then list them in the database.

The files go first, so the database never lists a song that isn't there.
"""

import math
import os
import random
import re
from collections.abc import Collection
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory

from gonk.audio import AudioError, read_audio
from gonk.backup import Backup
from gonk.convert import (
    DEFAULT_CONVERSION,
    Conversion,
    ConvertError,
    Original,
    check_ffmpeg,
    convert_files,
    estimate_converted_details,
    read_original,
)
from gonk.edit import Change, edit_database
from gonk.errors import GonkError
from gonk.folders import gonk_folder
from gonk.gpod import Database, NewTrack, Track, TrackChanges
from gonk.ipod_copy import list_unread_playlists, open_ipod
from gonk.ipod_files import State, read_database_files, sync_folder, write_checked
from gonk.mapping import TagMapping
from gonk.music_files import MUSIC_FOLDER, delete_unlisted_files, music_file_path
from gonk.songs import comparable_text
from gonk.tags import TagError, read_tags
from gonk.types import Progress, StrPath

# Room for the new database, and for folders that grow.
SPARE_BYTES = 20_000_000
# Encoders add a little silence, so the same song can differ slightly in length.
SAME_LENGTH_MS = 2000


class AddError(GonkError):
    """Music couldn't be added to an iPod."""


@dataclass(frozen=True)
class Added:
    """What `add_music` did, or would do.

    `skipped` and `missing` are files of songs that the iPod already lists. For those in `missing`,
    the iPod no longer has the music. `playlist_files_not_kept` has the names of on-the-go playlist
    files that libgpod doesn't add to the database. Only the backup keeps them. After a dry run, the
    sizes of the tracks in `converted` are estimates.
    """

    tracks: list[NewTrack]
    converted: list[NewTrack]
    skipped: list[str]
    missing: list[str]
    playlist_files_not_kept: list[str]
    backup: Backup | None


@dataclass(frozen=True)
class _SortedFiles:
    """Music files, sorted by what to do with them.

    `new` has the tracks to add, by source file. `originals` has the details of those that have to
    be converted. For them, the size of the track is an estimate. `skipped` and `missing` are the
    same as in `Added`.
    """

    new: dict[str, NewTrack]
    originals: dict[str, Original]
    skipped: list[str]
    missing: list[str]


def add_music(
    mountpoint: StrPath,
    sources: list[str],
    mapping: TagMapping,
    conversion: Conversion = DEFAULT_CONVERSION,
    *,
    dry_run: bool = False,
    progress: Progress | None = None,
) -> Added:
    """Add music files to an iPod, except songs that it already has.

    Files that iPods can't play are converted, and `progress` is called after each one. Everything
    is checked before the iPod is changed. If this fails, the copied files are deleted again.
    Raises `AddError`, or any of the errors of `edit_database`.
    """
    state = read_database_files(mountpoint)
    files = _sort_files(mountpoint, sources, mapping, conversion)
    new, originals = files.new, files.originals
    if not new:
        return Added([], [], files.skipped, files.missing, [], None)
    if originals:
        check_ffmpeg()
    # Converting can take long, so first find out whether the rest would work.
    _check_free_space(mountpoint, new.values())
    edit_database(mountpoint, _add_to_database(new), dry_run=True)
    backup = None
    if not dry_run:
        with _create_temporary_folder() as folder:
            converted = _convert_where_needed(files, Path(folder), conversion, progress)
            new = {
                source: _with_converted_details(new[source], converted.get(source))
                for source in new
            }
            _check_free_space(mountpoint, new.values())
            backup = _copy_music_and_edit_database(mountpoint, new, converted, state)
    return Added(
        tracks=list(new.values()),
        converted=[new[source] for source in originals],
        skipped=files.skipped,
        missing=files.missing,
        playlist_files_not_kept=list_unread_playlists(state),
        backup=backup,
    )


def _sort_files(
    mountpoint: StrPath, sources: list[str], mapping: TagMapping, conversion: Conversion
) -> _SortedFiles:
    """Read music files, and compare them with the songs on the iPod."""
    with open_ipod(mountpoint) as db:
        known: list[Track] = list(db.tracks())
    folders = _list_music_folders(Path(mountpoint))
    files = _SortedFiles({}, {}, [], [])
    for source in sources:
        if source in files.new:
            files.skipped.append(source)
            continue
        ipod_path = _choose_unused_path(mountpoint, folders, known)
        track, original = _read_new_track(source, mapping, conversion, ipod_path)
        size_is_known = original is None
        same = [other for other in known if _is_same_song(track, other, size_is_known)]
        if not same:
            files.new[source] = track
            if original:
                files.originals[source] = original
            known.append(track)
        elif any(
            other in files.new.values() or music_file_path(mountpoint, other).is_file()
            for other in same
        ):
            files.skipped.append(source)
        else:
            files.missing.append(source)
    return files


def _add_to_database(new: dict[str, NewTrack]) -> Change:
    """Return a change that adds tracks to a database."""

    def change(db: Database) -> TrackChanges:
        """Add the tracks, and say which ones are new."""
        return TrackChanges(added=frozenset([db.add_track(track) for track in new.values()]))

    return change


def _create_temporary_folder() -> TemporaryDirectory[str]:
    """Create a folder that is deleted after use. /tmp can be in memory, which is too small."""
    parent = gonk_folder("XDG_CACHE_HOME", ".cache")
    parent.mkdir(parents=True, exist_ok=True)
    # The songs are on the iPod by then, so failing to delete a file shouldn't look like an error.
    return TemporaryDirectory(dir=parent, ignore_cleanup_errors=True)


def _convert_where_needed(
    files: _SortedFiles, folder: Path, conversion: Conversion, progress: Progress | None
) -> dict[str, Path]:
    """Convert the files that need it into a folder. Returns the new file for each one."""
    if not files.originals:
        return {}
    _check_free_space(folder, [files.new[source] for source in files.originals], str(folder.parent))
    try:
        return convert_files(files.originals, folder, conversion, progress)
    except ConvertError as error:
        raise AddError(f"{error}. Nothing was added") from error


def _with_converted_details(track: NewTrack, converted: Path | None) -> NewTrack:
    """Return the track with the details of its converted file, instead of the estimates."""
    if not converted:
        return track
    audio = read_audio(converted)
    return replace(
        track,
        length_ms=audio.length_ms,
        bitrate_kbps=audio.bitrate_kbps,
        size_bytes=audio.size_bytes,
        sample_rate=audio.sample_rate,
    )


def _copy_music_and_edit_database(
    mountpoint: StrPath, new: dict[str, NewTrack], converted: dict[str, Path], state: State
) -> Backup | None:
    """Copy new music to the iPod, then change its database, and return the backup.

    `converted` has the files to copy instead of their sources, and `state` is the database that
    the songs were compared with. If this fails, the copied files are deleted again.
    """
    created: list[NewTrack] = []
    try:
        for source, track in new.items():
            target = music_file_path(mountpoint, track)
            # This fails if the file exists, so gonk never replaces or deletes another file.
            target.touch(exist_ok=False)
            created.append(track)
            _copy_music_file(converted.get(source, Path(source)), track, target)
        for folder in {music_file_path(mountpoint, track).parent for track in created}:
            sync_folder(folder)
        # Another program could have added the same songs in the meantime.
        if read_database_files(mountpoint) != state:
            raise AddError(
                "The iPod changed while gonk was converting or copying. Nothing was added"
            )
        return edit_database(mountpoint, _add_to_database(new))
    except BaseException:
        # After a late failure, the database can already list the new songs.
        delete_unlisted_files(mountpoint, created)
        raise


def _read_new_track(
    source: str, mapping: TagMapping, conversion: Conversion, ipod_path: str
) -> tuple[NewTrack, Original | None]:
    """Read a music file, and return the track the iPod would get.

    If the file has to be converted, this also returns its own details. `ipod_path` comes without
    an extension, because that depends on the format.
    """
    try:
        mapped = mapping.apply(read_tags(source))
        original = read_original(source)
        audio = (
            estimate_converted_details(source, original, conversion)
            if original
            else read_audio(source)
        )
    except (TagError, AudioError, ConvertError) as error:
        raise AddError(f"{source}: {error}. Nothing was added") from error
    text = {field.replace(" ", "_"): _storable(value) for field, value in mapped.text.items()}
    track = NewTrack(
        **text,
        compilation=mapped.compilation,
        year=mapped.year,
        track_number=mapped.track_number,
        track_total=mapped.track_total,
        disc_number=mapped.disc_number,
        disc_total=mapped.disc_total,
        ipod_path=ipod_path + audio.format.suffix,
        length_ms=audio.length_ms,
        bitrate_kbps=audio.bitrate_kbps,
        size_bytes=audio.size_bytes,
        is_podcast=False,
        file_type=audio.format.value,
        is_variable_bitrate=audio.is_variable_bitrate,
        sample_rate=audio.sample_rate,
        modified=audio.modified,
    )
    return track, original


def _storable(text: str) -> str:
    """Return text as the database can hold it. A file name can have bytes that aren't text."""
    return text.encode("utf-8", errors="replace").decode().split("\0")[0]


def _is_same_song(track: Track, other: Track, size_is_known: bool) -> bool:
    """Return whether two tracks look like the same song."""
    # Without tags, unrelated songs can share a title such as "01", which is the file name.
    # A missing tag is empty, or "?" with some mappings.
    has_tags = not {comparable_text(track.artist), comparable_text(track.album)} <= {"", "?"}
    if not has_tags and not (size_is_known and track.size_bytes == other.size_bytes):
        return False
    return (
        _comparable_name(track) == _comparable_name(other)
        and track.disc_number == other.disc_number
        and track.track_number == other.track_number
        and abs(track.length_ms - other.length_ms) <= SAME_LENGTH_MS
    )


def _comparable_name(track: Track) -> tuple[str, str, str]:
    """Return the title, artist and album of a song in the form that is compared."""
    return comparable_text(track.title), comparable_text(track.artist), comparable_text(track.album)


def _list_music_folders(mountpoint: Path) -> list[str]:
    """Return the names of the folders that hold an iPod's music, such as F00."""
    music = mountpoint / MUSIC_FOLDER
    paths = music.iterdir() if music.is_dir() else []
    folders = sorted(path.name for path in paths if re.fullmatch(r"[Ff][0-9]{2}", path.name))
    if not folders:
        raise AddError(f"The iPod has no music folders in {MUSIC_FOLDER}")
    return folders


def _choose_unused_path(mountpoint: StrPath, folders: list[str], known: list[Track]) -> str:
    """Choose a folder and an unused file name, written as the iPod does, without an extension.

    Undoing `gonk add` leaves files that the database doesn't list, so this checks the disk too.
    """
    used = {os.path.splitext(track.ipod_path)[0] for track in known}
    while True:
        folder = random.choice(folders)
        name = f"gonk{random.randrange(1_000_000):06}"
        path = f":iPod_Control:Music:{folder}:{name}"
        on_disk = any(Path(mountpoint, MUSIC_FOLDER, folder).glob(f"{name}.*"))
        if path not in used and not on_disk:
            return path


def _check_free_space(
    folder: StrPath, tracks: Collection[NewTrack], name: str = "The iPod"
) -> None:
    """Raise `AddError` if the music doesn't fit on a disk. Every file takes up whole blocks."""
    disk = os.statvfs(folder)
    blocks = sum(math.ceil(track.size_bytes / disk.f_frsize) for track in tracks)
    needed = blocks * disk.f_frsize + SPARE_BYTES
    free = disk.f_bavail * disk.f_frsize
    if needed > free:
        raise AddError(
            f"{name} has {free // 1_000_000} MB free, and this needs {needed // 1_000_000} MB"
        )


def _copy_music_file(source: Path, track: NewTrack, target: Path) -> None:
    """Copy a music file to the iPod, and check the copy."""
    data = source.read_bytes()
    if len(data) != track.size_bytes:
        raise AddError(f"{source}: The file changed while gonk was adding it")
    write_checked(target, data)
