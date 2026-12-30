"""Remember which file each song on an iPod came from, and which mappings were used.

`gonk update` needs both: the original tags are only in the source file, and a song without a
known source file can only be found with the mapping that it was added with.
"""

import json
from collections.abc import Collection, Iterable, Mapping
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from gonk.errors import GonkError
from gonk.folders import gonk_folder
from gonk.ipod_files import IpodFileError, sync_folder, write_checked
from gonk.mapping import TagMapping


class RecordError(GonkError):
    """The record of an iPod couldn't be read or saved."""


@dataclass(frozen=True)
class Source:
    """The music file that a song came from.

    Its length shows whether the path still has the same music. Changing tags hardly affects it.
    """

    path: str
    length_ms: int


@dataclass(frozen=True)
class SourceRecord:
    """What gonk remembers about an iPod.

    `sources` has the source file of each song, by `dbid`. `mappings` has the scripts of every
    mapping that was used, oldest first.
    """

    sources: dict[int, Source] = field(default_factory=dict)
    mappings: list[dict[str, str]] = field(default_factory=list)


def read_record(ipod_ids: list[str]) -> SourceRecord:
    """Return what gonk remembers about the iPod with these IDs. That can be nothing.

    Raises `RecordError` if there are no IDs, or if a record can't be read.
    """
    if not ipod_ids:
        raise RecordError("The iPod doesn't say which one it is")
    merged = SourceRecord()
    # An iPod can get a better ID later, so there may be a record under another one. The best ID
    # comes last here, because its record is the newest.
    for ipod_id in reversed(ipod_ids):
        merged = _merge_records(merged, _read_record_file(_record_path(ipod_id)))
    return merged


def remember_sources(
    ipod_ids: list[str], sources: Mapping[int, Source], mappings: Iterable[TagMapping]
) -> None:
    """Record the source files of songs, by `dbid`, and the mappings that were used for them.

    Raises `RecordError` if this fails. The old record is then still there.
    """
    # os.path.abspath would remove "..", which leads somewhere else after a symbolic link.
    absolute = {
        track_id: replace(source, path=str(Path(source.path).absolute()))
        for track_id, source in sources.items()
    }
    new_record = SourceRecord(absolute, [mapping.scripts for mapping in mappings])
    _save_record(ipod_ids, _merge_records(read_record(ipod_ids), new_record))


def forget_sources(ipod_ids: list[str], track_ids: Collection[int]) -> None:
    """Drop songs from the record. Raises `RecordError` if this fails."""
    record = read_record(ipod_ids)
    remaining_sources = {
        track_id: source for track_id, source in record.sources.items() if track_id not in track_ids
    }
    if remaining_sources != record.sources:
        _save_record(ipod_ids, SourceRecord(remaining_sources, record.mappings))


def _merge_records(old: SourceRecord, new: SourceRecord) -> SourceRecord:
    """Add a newer record to an older one."""
    added = [scripts for scripts in new.mappings if scripts not in old.mappings]
    return SourceRecord({**old.sources, **new.sources}, [*old.mappings, *added])


def _read_record_file(path: Path) -> SourceRecord:
    """Read a record, which is empty if the file doesn't exist."""
    try:
        saved = json.loads(path.read_bytes())
        return SourceRecord(
            sources={
                int(track_id): Source(str(source["path"]), int(source["length_ms"]))
                for track_id, source in saved["sources"].items()
            },
            mappings=[dict(scripts) for scripts in saved["mappings"]],
        )
    except FileNotFoundError:
        return SourceRecord()
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise RecordError(f"{path} can't be read") from error


def _save_record(ipod_ids: list[str], record: SourceRecord) -> None:
    """Replace an iPod's record in one go, so that a failure leaves the old one."""
    path = _record_path(ipod_ids[0])
    unfinished = path.with_suffix(".unfinished")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        write_checked(unfinished, json.dumps(asdict(record), indent=2).encode())
        unfinished.replace(path)
        sync_folder(path.parent)
    except (IpodFileError, OSError) as error:
        raise RecordError(f"{path} can't be saved: {error}") from error


def _record_path(ipod_id: str) -> Path:
    """Return where the record under an ID is, or would be."""
    return gonk_folder("XDG_DATA_HOME", ".local/share") / "ipods" / f"{ipod_id}.json"
