import errno
import os
from pathlib import Path
from typing import Any

import pytest
from helpers import ITUNES, NEW, OLD, fail_on_call, names, put

from gonk import ipod_files
from gonk.ipod_files import IpodFileError


@pytest.fixture
def ipod(tmp_path: Path) -> Path:
    """A folder with an iPod's database files. They are only a few bytes."""
    put(tmp_path, OLD)
    return tmp_path


@pytest.mark.parametrize(
    ("owner", "name", "number"),
    [
        (os, "fsync", 1),
        (os, "fsync", 3),
        (os, "fsync", 4),
        (Path, "rename", 1),
        (Path, "rename", 2),
        (Path, "replace", 1),
    ],
)
def test_failure_before_the_swap_changes_nothing(
    ipod: Path, owner: Any, name: str, number: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The old files are all still there, without any temporary ones."""
    monkeypatch.setattr(owner, name, fail_on_call(number, getattr(owner, name)))
    with pytest.raises(OSError, match="Input/output"):
        ipod_files.replace_database_files(ipod, NEW, OLD)
    assert ipod_files.read_database_files(ipod) == OLD
    assert names(ipod) == set(OLD)


@pytest.mark.parametrize(
    ("owner", "name", "number"), [(os, "fsync", 5), (Path, "replace", 2), (os, "fsync", 6)]
)
def test_failure_after_the_swap(
    ipod: Path, owner: Any, name: str, number: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The new database is complete, and the old play counts are never left next to it."""
    monkeypatch.setattr(owner, name, fail_on_call(number, getattr(owner, name)))
    with pytest.raises(OSError, match="Input/output"):
        ipod_files.replace_database_files(ipod, NEW, OLD)
    state = ipod_files.read_database_files(ipod)
    assert state["iTunesDB"] == b"mhbd new"
    assert state.items() <= NEW.items()


def test_failure_while_putting_files_back(ipod: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A file that can't be put back is left under its temporary name, and the others return."""
    rename = Path.rename
    stuck: list[str] = []

    def fail(path: Path, target: Path) -> Path:
        """Fail to put the first file back."""
        if path.name.endswith(".gonk-old") and not stuck:
            stuck.append(target.name)
            raise OSError(errno.EIO, "Input/output error")
        return rename(path, target)

    monkeypatch.setattr(Path, "rename", fail)
    monkeypatch.setattr(Path, "replace", fail_on_call(1, Path.replace))
    with pytest.raises(OSError, match="Input/output"):
        ipod_files.replace_database_files(ipod, NEW, OLD)
    [name] = stuck
    assert names(ipod) == OLD.keys() - {name} | {f"{name}.gonk-old"}
    assert (ipod / ITUNES / f"{name}.gonk-old").read_bytes() == OLD[name]


def test_order_of_changes(ipod: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The disk is synced around the swap, so the old play counts can't meet the new database."""
    steps: list[str] = []

    def record(owner: Any, name: str, label: str) -> None:
        """Note each call of a function before running it."""
        original = getattr(owner, name)

        def wrapper(*args: Any) -> Any:
            """Note the call, then run the function."""
            steps.append(label)
            return original(*args)

        monkeypatch.setattr(owner, name, wrapper)

    record(Path, "rename", "aside")
    record(Path, "replace", "replace")
    record(ipod_files, "sync_folder", "sync")
    ipod_files.replace_database_files(ipod, NEW, OLD)
    assert steps == ["aside", "aside", "sync", "replace", "sync", "replace", "replace", "sync"]


def test_database_changed_by_another_program(ipod: Path) -> None:
    """gonk doesn't overwrite changes it hasn't seen."""
    changed = {**OLD, "iTunesDB": b"changed"}
    put(ipod, changed)
    with pytest.raises(IpodFileError, match="changed in the meantime"):
        ipod_files.replace_database_files(ipod, NEW, OLD)
    assert ipod_files.read_database_files(ipod) == changed
    assert names(ipod) == set(changed)


def test_file_that_was_not_written_correctly(ipod: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """New files are read back before they replace anything."""
    read = Path.read_bytes
    monkeypatch.setattr(
        Path, "read_bytes", lambda path: b"" if path.name.endswith(".gonk-new") else read(path)
    )
    with pytest.raises(IpodFileError, match="was not written correctly"):
        ipod_files.replace_database_files(ipod, NEW, OLD)
    assert ipod_files.read_database_files(ipod) == OLD
    assert names(ipod) == set(OLD)


def test_leftovers_of_an_interrupted_restore(ipod: Path) -> None:
    """Temporary files from a computer that lost power are removed, and nothing else is."""
    for name in ("iTunesDB.gonk-new", "Play Counts.gonk-old", "other.gonk-new"):
        (ipod / ITUNES / name).write_bytes(b"leftover")
    ipod_files.replace_database_files(ipod, NEW, OLD)
    assert ipod_files.read_database_files(ipod) == NEW
    assert names(ipod) == {*NEW, "other.gonk-new"}
