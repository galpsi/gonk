"""Add music to an iPod: copy the files, then list them in the database.

The files go first, so the database never lists a song that isn't there.
"""

import math
import os
import random
import re
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from gonk.audio import AudioError, read_audio
from gonk.backup import Backup
from gonk.edit import Change, edit
from gonk.errors import GonkError
from gonk.gpod import Database, NewTrack, Track, TrackChanges
from gonk.ipod_copy import PLAYLIST, open_ipod, playlists_read
from gonk.ipod_files import State, read_state, sync_folder, write_checked
from gonk.mapping import TagMapping
from gonk.tags import TagError, read_tags

MUSIC_FOLDER = "iPod_Control/Music"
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
    the iPod no longer has the music. `left_out` has the names of on-the-go playlist files that
    libgpod doesn't add to the database. They are only kept in the backup.
    """

    tracks: list[NewTrack]
    skipped: list[str]
    missing: list[str]
    left_out: list[str]
    backup: Backup | None


def add_music(
    mountpoint: str | os.PathLike[str],
    sources: list[str],
    mapping: TagMapping,
    *,
    dry_run: bool = False,
) -> Added:
    """Add music files to an iPod, except songs that it already has.

    Everything is checked before the iPod is changed. If this fails, the copied files are deleted
    again. Raises `AddError`, or any of the errors of `edit`.
    """
    left_out = _unread_playlists(read_state(mountpoint))
    new, skipped, missing = _sort_files(mountpoint, sources, mapping)
    if not new:
        return Added([], skipped, missing, [], None)
    tracks = list(new.values())
    _check_space(mountpoint, tracks)

    def change(db: Database) -> TrackChanges:
        """Add the tracks to the database."""
        return TrackChanges(added=frozenset([db.add_track(track) for track in tracks]))

    edit(mountpoint, change, dry_run=True)
    backup = None if dry_run else _copy_and_edit(mountpoint, new, change)
    return Added(tracks, skipped, missing, left_out, backup)


def _sort_files(
    mountpoint: str | os.PathLike[str], sources: list[str], mapping: TagMapping
) -> tuple[dict[str, NewTrack], list[str], list[str]]:
    """Read music files, and compare them with the songs on the iPod.

    Returns the new tracks by source file, and then the `skipped` and `missing` files of `Added`.
    """
    with open_ipod(mountpoint) as db:
        known: list[Track] = list(db.tracks())
    folders = _music_folders(Path(mountpoint))
    new: dict[str, NewTrack] = {}
    skipped, missing = [], []
    for source in sources:
        track = _new_track(source, mapping, _free_path(mountpoint, folders, known))
        same = [other for other in known if _is_same_song(track, other)]
        if not same:
            new[source] = track
            known.append(track)
        elif any(other in new.values() or _on_disk(mountpoint, other).is_file() for other in same):
            skipped.append(source)
        else:
            missing.append(source)
    return new, skipped, missing


def _copy_and_edit(
    mountpoint: str | os.PathLike[str], new: dict[str, NewTrack], change: Change
) -> Backup | None:
    """Copy new music to the iPod, then change its database, and return the backup.

    If this fails, the copied files are deleted again.
    """
    created: list[NewTrack] = []
    try:
        for source, track in new.items():
            target = _on_disk(mountpoint, track)
            # This fails if the file exists, so gonk never replaces or deletes another file.
            target.touch(exist_ok=False)
            created.append(track)
            _copy(source, track, target)
        for folder in {_on_disk(mountpoint, track).parent for track in created}:
            sync_folder(folder)
        return edit(mountpoint, change)
    except BaseException:
        _delete_unlisted(mountpoint, created)
        raise


def _new_track(source: str, mapping: TagMapping, ipod_path: str) -> NewTrack:
    """Read a music file, and return the track the iPod would get.

    `ipod_path` comes without an extension, because that depends on the format.
    """
    try:
        mapped = mapping.apply(read_tags(source))
        audio = read_audio(source)
    except (TagError, AudioError) as error:
        raise AddError(f"{source}: {error}. Nothing was added") from error
    text = {field.replace(" ", "_"): _storable(value) for field, value in mapped.text.items()}
    return NewTrack(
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
        file_type=audio.format.value,
        is_variable_bitrate=audio.is_variable_bitrate,
        sample_rate=audio.sample_rate,
        modified=audio.modified,
    )


def _storable(text: str) -> str:
    """Return text as the database can hold it. A file name can have bytes that aren't text."""
    return text.encode("utf-8", errors="replace").decode().split("\0")[0]


def _is_same_song(track: Track, other: Track) -> bool:
    """Return whether two tracks look like the same song."""
    # Without tags, unrelated songs can share a title such as "01", which is the file name.
    # A missing tag is empty, or "?" with some mappings.
    has_tags = not {track.artist, track.album} <= {"", "?"}
    if not has_tags and track.size_bytes != other.size_bytes:
        return False
    return (
        (track.title, track.artist, track.album, track.disc_number, track.track_number)
        == (other.title, other.artist, other.album, other.disc_number, other.track_number)
    ) and abs(track.length_ms - other.length_ms) <= SAME_LENGTH_MS


def _music_folders(mountpoint: Path) -> list[str]:
    """Return the names of the folders that hold an iPod's music, such as F00."""
    music = mountpoint / MUSIC_FOLDER
    paths = music.iterdir() if music.is_dir() else []
    folders = sorted(path.name for path in paths if re.fullmatch(r"[Ff][0-9]{2}", path.name))
    if not folders:
        raise AddError(f"The iPod has no music folders in {MUSIC_FOLDER}")
    return folders


def _free_path(mountpoint: str | os.PathLike[str], folders: list[str], known: list[Track]) -> str:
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


def _on_disk(mountpoint: str | os.PathLike[str], track: Track) -> Path:
    """Return where a track's music file is on this computer."""
    return Path(mountpoint, *track.ipod_path.strip(":").split(":"))


def _check_space(mountpoint: str | os.PathLike[str], tracks: list[NewTrack]) -> None:
    """Raise `AddError` if the music doesn't fit. Every file takes up whole blocks."""
    disk = os.statvfs(mountpoint)
    blocks = sum(math.ceil(track.size_bytes / disk.f_frsize) for track in tracks)
    needed = blocks * disk.f_frsize + SPARE_BYTES
    free = disk.f_bavail * disk.f_frsize
    if needed > free:
        raise AddError(
            f"The iPod has {free // 1_000_000} MB free, and this needs {needed // 1_000_000} MB"
        )


def _copy(source: str, track: NewTrack, target: Path) -> None:
    """Copy a music file to the iPod, and check the copy."""
    data = Path(source).read_bytes()
    if len(data) != track.size_bytes:
        raise AddError(f"{source}: The file changed while gonk was adding it")
    write_checked(target, data)


def _delete_unlisted(mountpoint: str | os.PathLike[str], tracks: list[NewTrack]) -> None:
    """Delete copied files, unless the iPod's database lists them or can't be read.

    A failure right after the database was replaced leaves the new songs in it.
    """
    with suppress(GonkError, OSError):
        with open_ipod(mountpoint) as db:
            listed = {track.ipod_path for track in db.tracks()}
        for track in tracks:
            if track.ipod_path not in listed:
                # One file that can't be deleted shouldn't keep the others.
                with suppress(OSError):
                    _on_disk(mountpoint, track).unlink(missing_ok=True)


def _unread_playlists(state: State) -> list[str]:
    """Return the on-the-go playlist files that have a playlist, but that libgpod doesn't read."""
    full = {name for name, data in state.items() if data and name.startswith(PLAYLIST)}
    return sorted(full - set(playlists_read(state)))
