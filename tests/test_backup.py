import errno
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import add_tracks
from test_ls import files_in

from gonk import backup, ipod_files
from gonk.cli import main
from gonk.device import read_ipod_ids
from gonk.gpod import Database
from gonk.ipod_files import IpodFileError, State

ITUNES = "iPod_Control/iTunes"
OLD: State = {"iTunesDB": b"mhbd old", "Play Counts": b"old plays", "OTGPlaylistInfo": b"old list"}
NEW: State = {
    "iTunesDB": b"mhbd new",
    "Play Counts": b"new plays",
    "OTGPlaylistInfo_1": b"new list",
}


def put(mountpoint: Path, state: State) -> None:
    """Make these the only files in an iPod's database folder."""
    folder = mountpoint / ITUNES
    folder.mkdir(parents=True, exist_ok=True)
    for path in folder.iterdir():
        path.unlink()
    for name, data in state.items():
        (folder / name).write_bytes(data)


def names(mountpoint: Path) -> set[str]:
    """Return the names of the files in an iPod's database folder."""
    return {path.name for path in (mountpoint / ITUNES).iterdir()}


@pytest.fixture
def ipod(tmp_path: Path) -> Path:
    """A folder that looks like an iPod with an ID. Its database is only a few bytes."""
    mountpoint = tmp_path / "my ipod"
    put(mountpoint, OLD)
    device = mountpoint / "iPod_Control/Device"
    device.mkdir()
    (device / "SysInfo").write_text("BoardHwName: iPod Q22\nFirewireGuid: 0x000A27\n")
    return mountpoint


# Finding out which iPod it is


@pytest.mark.parametrize(
    ("sysinfo", "expected"),
    [
        ("pszSerialNumber: JQ1\nFirewireGuid: 0x000A27\n", ["0x000A27", "JQ1"]),
        ("ModelNumStr: M9800\npszSerialNumber: JQ1\n", ["JQ1"]),
        ("FirewireGuid: \npszSerialNumber: JQ1\n", ["JQ1"]),
        ("FirewireGuid:\nModelNumStr: M9800\n", []),
        ("FirewireGuid: ../../elsewhere\n", []),
    ],
)
def test_ipod_ids(ipod: Path, sysinfo: str, expected: list[str]) -> None:
    """The IDs are safe to use as folder names, and may be missing."""
    (ipod / "iPod_Control/Device/SysInfo").write_text(sysinfo)
    assert read_ipod_ids(ipod) == expected


def test_ipod_without_sysinfo(tmp_path: Path) -> None:
    """An iPod without the file has no ID."""
    assert read_ipod_ids(tmp_path) == []


# Backups


def test_backup_and_restore_a_real_database(fake_ipod: Path) -> None:
    """A database written by libgpod opens again with the same tracks after a restore."""
    (fake_ipod / "iPod_Control/Device/SysInfo").write_text("FirewireGuid: 0x1\n")
    add_tracks(fake_ipod, [{"title": "One"}], "Favourites")
    assert main(["backup", str(fake_ipod)]) == 0
    before = ipod_files.read_state(fake_ipod)
    add_tracks(fake_ipod, [{"title": "Two"}], "More")
    assert main(["restore", str(fake_ipod)]) == 0
    assert ipod_files.read_state(fake_ipod) == before
    with Database.open(fake_ipod) as db:
        assert [track.title for track in db.tracks()] == ["One"]


def test_backup_only_reads_the_ipod(
    ipod: Path, data_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The backup is saved on the computer, with every file that belongs to the database."""
    (ipod / ITUNES / "iTunesPrefs").write_bytes(b"not part of the database")
    before = files_in(ipod)
    assert main(["backup", str(ipod)]) == 0
    assert files_in(ipod) == before
    [saved] = backup.list_backups(["0x000A27"])
    assert saved.folder.parent == data_home / "gonk/backups/0x000A27"
    assert str(saved.folder) in capsys.readouterr().out
    assert backup.load_state(saved) == OLD


@pytest.mark.usefixtures("no_libgpod")
def test_works_without_libgpod(ipod: Path) -> None:
    """Backups are plain files, so they can be restored even if libgpod is missing."""
    assert main(["backup", str(ipod)]) == 0
    put(ipod, NEW)
    assert main(["restore", str(ipod)]) == 0
    assert ipod_files.read_state(ipod) == OLD


def test_backups_made_in_the_same_second(ipod: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A backup never replaces another one."""
    monkeypatch.setattr("time.time", lambda: 1_800_000_000.0)
    first, second = backup.save_backup(["id"], OLD), backup.save_backup(["id"], NEW)
    assert second.folder.name == f"{first.folder.name}_2"
    assert backup.load_state(first) == OLD


def test_interrupted_backup_is_not_listed(monkeypatch: pytest.MonkeyPatch, data_home: Path) -> None:
    """If a backup can't be finished, nothing of it is left."""

    def fail(*_: object) -> None:
        """Fail as if the disk were full."""
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr("os.fsync", fail)
    with pytest.raises(OSError, match="No space"):
        backup.save_backup(["id"], OLD)
    assert list((data_home / "gonk/backups/id").iterdir()) == []


def test_folders_that_are_not_backups(data_home: Path) -> None:
    """Unfinished and unreadable backups are left out of the list."""
    parent = data_home / "gonk/backups/id"
    good = backup.save_backup(["id"], OLD)
    details = (good.folder / "backup.json").read_text()
    for name, text in [(".unfinished-a", details), ("broken", "{"), ("other", "{}")]:
        (parent / name).mkdir()
        (parent / name / "backup.json").write_text(text)
    (parent / "empty").mkdir()
    assert backup.list_backups(["id"]) == [good]


def test_relative_data_home_is_ignored(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Without a usable XDG_DATA_HOME, backups go to ~/.local/share."""
    monkeypatch.setenv("XDG_DATA_HOME", "relative")
    monkeypatch.setenv("HOME", str(tmp_path))
    saved = backup.save_backup(["id"], OLD)
    assert saved.folder.parent == tmp_path / ".local/share/gonk/backups/id"


# Restoring


def test_restore_replaces_every_file(ipod: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Files that only exist on one side are added or removed, and other files are kept."""
    assert main(["backup", str(ipod)]) == 0
    put(ipod, {**NEW, "iTunesPrefs": b"keep"})
    assert main(["restore", str(ipod)]) == 0
    assert ipod_files.read_state(ipod) == OLD
    assert names(ipod) == {*OLD, "iTunesPrefs"}
    assert "won't play" in capsys.readouterr().out


def test_restore_can_be_undone(ipod: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The replaced database is backed up, and only used again when it is asked for by name."""
    main(["backup", str(ipod)])
    put(ipod, NEW)
    main(["restore", str(ipod)])
    automatic = next(saved for saved in backup.list_backups(["0x000A27"]) if saved.is_automatic)
    assert f"gonk restore '{ipod}' --from {automatic.name}" in capsys.readouterr().out

    assert main(["restore", str(ipod)]) == 0
    assert "already matches" in capsys.readouterr().out
    assert ipod_files.read_state(ipod) == OLD

    assert main(["restore", str(ipod), "--from", automatic.name]) == 0
    assert ipod_files.read_state(ipod) == NEW


def test_restore_uses_the_newest_backup(ipod: Path) -> None:
    """Without a name, the last backup the user made is used."""
    main(["backup", str(ipod)])
    put(ipod, NEW)
    main(["backup", str(ipod)])
    put(ipod, {"iTunesDB": b"mhbd newest"})
    assert main(["restore", str(ipod)]) == 0
    assert ipod_files.read_state(ipod) == NEW


def test_restore_when_the_database_is_missing(
    ipod: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """This is when a backup is needed most."""
    main(["backup", str(ipod)])
    put(ipod, {})
    capsys.readouterr()
    assert main(["restore", str(ipod)]) == 0
    assert ipod_files.read_state(ipod) == OLD
    assert "undo" not in capsys.readouterr().out


def test_play_counts_without_a_database_are_kept(
    ipod: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """They can't be restored on their own, but the user is told where they are."""
    main(["backup", str(ipod)])
    put(ipod, {"Play Counts": b"left behind"})
    assert main(["restore", str(ipod)]) == 0
    automatic = backup.list_backups(["0x000A27"])[0]
    assert (automatic.folder / "Play Counts").read_bytes() == b"left behind"
    output = capsys.readouterr().out
    assert str(automatic.folder) in output
    assert "undo" not in output


@pytest.mark.parametrize("option", ["--dry-run", "--list"])
def test_options_that_change_nothing(
    ipod: Path, data_home: Path, option: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """--dry-run and --list only read, and make no backup either."""
    main(["backup", str(ipod)])
    put(ipod, NEW)
    before = files_in(ipod), files_in(data_home)
    assert main(["restore", str(ipod), option]) == 0
    assert (files_in(ipod), files_in(data_home)) == before
    [saved] = backup.list_backups(["0x000A27"])
    assert saved.name in capsys.readouterr().out


def test_list_marks_automatic_backups(ipod: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The newest backup comes first, and the automatic one says what it is."""
    main(["restore", str(ipod), "--list"])
    assert "There are no backups" in capsys.readouterr().out
    main(["backup", str(ipod)])
    put(ipod, NEW)
    main(["restore", str(ipod)])
    capsys.readouterr()
    main(["restore", str(ipod), "--list"])
    first, second = capsys.readouterr().out.splitlines()
    assert "automatic" in first
    assert "automatic" not in second


def test_other_ipods_backups_are_not_used(ipod: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A backup of another iPod can't be restored, even by name."""
    other = backup.save_backup(["another"], NEW)
    assert main(["restore", str(ipod)]) == 1
    assert "There are no backups" in capsys.readouterr().err
    assert main(["restore", str(ipod), "--from", other.name]) == 1
    assert main(["restore", str(ipod), "--from", f"../{other.name}"]) == 1
    assert "no backup named" in capsys.readouterr().err
    assert ipod_files.read_state(ipod) == OLD


def test_ipod_without_an_id(ipod: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Its backups could belong to another iPod, so the user has to choose one."""
    (ipod / "iPod_Control/Device/SysInfo").unlink()
    assert main(["backup", str(ipod)]) == 0
    put(ipod, NEW)
    assert main(["restore", str(ipod)]) == 1
    assert "--from" in capsys.readouterr().err
    [saved] = backup.list_backups([])
    assert main(["restore", str(ipod), "--from", saved.name]) == 0
    assert ipod_files.read_state(ipod) == OLD


def test_ipod_that_lost_its_id(ipod: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Every iPod's backups are listed, and the user can choose one of them."""
    main(["backup", str(ipod)])
    put(ipod, NEW)
    (ipod / "iPod_Control/Device/SysInfo").unlink()
    capsys.readouterr()
    assert main(["restore", str(ipod), "--list"]) == 0
    name = capsys.readouterr().out.split()[0]
    assert name.startswith("0x000A27/")
    assert main(["restore", str(ipod)]) == 1
    assert main(["restore", str(ipod), "--from", name]) == 0
    assert ipod_files.read_state(ipod) == OLD


def test_ipod_that_got_another_id(ipod: Path) -> None:
    """Backups made under the serial number are still found once there is a FirewireGuid."""
    sysinfo = ipod / "iPod_Control/Device/SysInfo"
    sysinfo.write_text("pszSerialNumber: JQ1\n")
    main(["backup", str(ipod)])
    put(ipod, NEW)
    sysinfo.write_text("pszSerialNumber: JQ1\nFirewireGuid: 0x000A27\n")
    assert main(["restore", str(ipod)]) == 0
    assert ipod_files.read_state(ipod) == OLD


@pytest.mark.parametrize("data", [b"", bytes(100)])
def test_damaged_database(ipod: Path, data: bytes, capsys: pytest.CaptureFixture[str]) -> None:
    """It doesn't become the newest backup, but it can be replaced by a good one."""
    main(["backup", str(ipod)])
    put(ipod, {"iTunesDB": data})
    assert main(["backup", str(ipod)]) == 1
    assert "damaged" in capsys.readouterr().err
    assert main(["restore", str(ipod)]) == 0
    assert ipod_files.read_state(ipod) == OLD


def test_damaged_backup_is_refused(ipod: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A backup with a changed, missing or unexpected file is never put on an iPod."""
    main(["backup", str(ipod)])
    put(ipod, NEW)
    [saved] = backup.list_backups(["0x000A27"])
    (saved.folder / "Play Counts").write_bytes(b"changed")
    assert main(["restore", str(ipod)]) == 1
    (saved.folder / "Play Counts").unlink()
    assert main(["restore", str(ipod)]) == 1
    assert capsys.readouterr().err.count("is damaged: Play Counts has changed") == 2

    details = json.loads((saved.folder / "backup.json").read_text())
    for checksums in ({"iTunesDB": details["checksums"]["iTunesDB"], "../SysInfo": "0"}, {}):
        details["checksums"] = checksums
        (saved.folder / "backup.json").write_text(json.dumps(details))
        assert main(["restore", str(ipod)]) == 1
    errors = capsys.readouterr().err
    assert "unexpected file: ../SysInfo" in errors
    assert "has no database" in errors
    assert ipod_files.read_state(ipod) == NEW


def test_folders_that_are_not_an_ipod(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The errors say what is missing."""
    assert main(["backup", str(tmp_path / "missing")]) == 1
    assert main(["restore", str(tmp_path / "missing"), "--list"]) == 1
    assert capsys.readouterr().err.count("There is no folder at") == 2
    assert main(["backup", str(tmp_path)]) == 1
    assert "There is no iPod at" in capsys.readouterr().err
    put(tmp_path, {})
    assert main(["backup", str(tmp_path)]) == 1
    assert "no database to back up" in capsys.readouterr().err


# Failures while the iPod is being changed


def fail_on_call(number: int, function: Callable[..., Any]) -> Callable[..., Any]:
    """Wrap a function so that one of its calls fails, as if the iPod were unplugged."""
    calls = 0

    def wrapper(*args: Any, **kwargs: Any) -> Any:
        """Count the call, and fail if it is the chosen one."""
        nonlocal calls
        calls += 1
        if calls == number:
            raise OSError(errno.EIO, "Input/output error")
        return function(*args, **kwargs)

    return wrapper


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
        ipod_files.install(ipod, NEW, OLD)
    assert ipod_files.read_state(ipod) == OLD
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
        ipod_files.install(ipod, NEW, OLD)
    state = ipod_files.read_state(ipod)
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
        ipod_files.install(ipod, NEW, OLD)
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
    ipod_files.install(ipod, NEW, OLD)
    assert steps == ["aside", "aside", "sync", "replace", "sync", "replace", "replace", "sync"]


def test_backup_is_synced(monkeypatch: pytest.MonkeyPatch) -> None:
    """The backup's folders are on the disk before the iPod is changed."""
    synced: list[Path] = []
    monkeypatch.setattr(backup, "sync_folder", synced.append)
    saved = backup.save_backup(["id"], OLD)
    assert synced[0].name.startswith(".unfinished-")
    assert saved.folder.parent in synced[1:]


def test_failed_restore_names_the_backup(
    ipod: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The error says where the database from before the restore can be found."""
    main(["backup", str(ipod)])
    put(ipod, NEW)
    monkeypatch.setattr(Path, "replace", fail_on_call(1, Path.replace))
    assert main(["restore", str(ipod)]) == 1
    automatic = backup.list_backups(["0x000A27"])[0]
    assert automatic.is_automatic
    assert f"backed up as {automatic.name}" in capsys.readouterr().err
    assert ipod_files.read_state(ipod) == NEW


def test_database_changed_by_another_program(ipod: Path) -> None:
    """gonk doesn't overwrite changes it hasn't seen."""
    changed = {**OLD, "iTunesDB": b"changed"}
    put(ipod, changed)
    with pytest.raises(IpodFileError, match="changed in the meantime"):
        ipod_files.install(ipod, NEW, OLD)
    assert ipod_files.read_state(ipod) == changed
    assert names(ipod) == set(changed)


def test_file_that_was_not_written_correctly(ipod: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """New files are read back before they replace anything."""
    read = Path.read_bytes
    monkeypatch.setattr(
        Path, "read_bytes", lambda path: b"" if path.name.endswith(".gonk-new") else read(path)
    )
    with pytest.raises(IpodFileError, match="was not written correctly"):
        ipod_files.install(ipod, NEW, OLD)
    assert ipod_files.read_state(ipod) == OLD
    assert names(ipod) == set(OLD)


def test_leftovers_of_an_interrupted_restore(ipod: Path) -> None:
    """Temporary files from a computer that lost power are removed, and nothing else is."""
    for name in ("iTunesDB.gonk-new", "Play Counts.gonk-old", "other.gonk-new"):
        (ipod / ITUNES / name).write_bytes(b"leftover")
    ipod_files.install(ipod, NEW, OLD)
    assert ipod_files.read_state(ipod) == NEW
    assert names(ipod) == {*NEW, "other.gonk-new"}
