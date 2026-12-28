from pathlib import Path

import pytest
from audio_files import make_mp3
from helpers import files_in
from mutagen.easyid3 import EasyID3

from gonk.audio import AudioFormat
from gonk.cli import main
from gonk.config import Config, read_config
from gonk.convert import Conversion

ALBUM = "[$year(%date%): ]%album%"


@pytest.fixture
def song(tmp_path: Path) -> Path:
    """An MP3 file with tags."""
    path = make_mp3(tmp_path / "joga.mp3")
    tags = EasyID3()
    tags.update({"title": "Jóga", "artist": "Björk", "album": "Homogenic", "date": "1997"})
    tags.save(path)
    return path


def test_same_result_as_map(
    config_file: Path, song: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """It doesn't matter whether a script is in the file or on the command line."""
    options = ["--map", f"album={ALBUM}", "--map", "album artist='(none)'"]
    assert main(["preview", str(song), *options]) == 0
    expected = capsys.readouterr().out
    assert "1997: Homogenic" in expected
    config_file.write_text(f'[mapping]\nalbum = "{ALBUM}"\n"album artist" = "\'(none)\'"\n')
    assert main(["preview", str(song)]) == 0
    assert capsys.readouterr().out == expected


def test_map_replaces_one_field(
    config_file: Path, song: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The file's other scripts are still used."""
    config_file.write_text('[mapping]\nalbum = "from file"\ngenre = "from file"\n')
    assert main(["preview", str(song), "--map", "album=from map"]) == 0
    output = capsys.readouterr().out
    assert "album:             from map\n" in output
    assert "genre:             from file\n" in output


def test_add_uses_the_file(
    config_file: Path, fake_ipod: Path, song: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The iPod gets the text from the file's scripts."""
    config_file.write_text(f'[mapping]\nalbum = "{ALBUM}"\n')
    assert main(["add", str(fake_ipod), str(song)]) == 0
    capsys.readouterr()
    assert main(["ls", str(fake_ipod)]) == 0
    assert "Björk - 1997: Homogenic - Jóga" in capsys.readouterr().out


@pytest.mark.parametrize("text", ["", "# nothing yet\n", "[mapping]\n[conversion]\n"])
def test_file_without_settings(config_file: Path, text: str) -> None:
    """A file can be there without changing anything."""
    config_file.write_text(text)
    assert read_config() == Config()


def test_no_file() -> None:
    """The file is optional."""
    assert read_config() == Config()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('format = "alac"', Conversion(AudioFormat.ALAC, 256)),
        ("bitrate = 160", Conversion(AudioFormat.AAC, 160)),
        ('format = "aac"\nbitrate = 320', Conversion(AudioFormat.AAC, 320)),
        ("bitrate = 16", Conversion(AudioFormat.AAC, 16)),
    ],
)
def test_conversion(config_file: Path, text: str, expected: Conversion) -> None:
    """Settings that aren't in the file keep their defaults."""
    config_file.write_text(f"[conversion]\n{text}\n")
    assert read_config() == Config(conversion=expected)


def test_long_script(config_file: Path) -> None:
    """A script can use several lines, with comments of its own."""
    script = "// Year first\n[$year(%date%): ]\n%album%\n"
    config_file.write_text(f'[mapping]\nalbum = """\n{script}"""\n')
    assert read_config().scripts == {"album": script}


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('[mapping]\nalbum artist = "a"\n', "line 2"),
        ('[mapping]\nalbum = "a"\nalbum = "b"\n', "line 3"),
        ('[mapping]\nalbun = "a"\n', "Unknown iPod field 'albun'"),
        ('[mapping]\nalbum = "$nope(a)"\n', "Mistake in the script for album: "),
        ("[mapping]\nalbum = 1\n", "The script for album should be text"),
        ('[mappings]\nalbum = "a"\n', "Unknown setting 'mappings'"),
        ('album = "a"\n', "Unknown setting 'album'. Settings go under [mapping] or"),
        ('mapping = "a"\n', "mapping should be a section"),
        ('[mapping]\nalbum = "\udcff"\n', "can't decode byte"),
        ("conversion = 256\n", "conversion should be a section"),
        ('[conversion]\ncodec = "aac"\n', "Unknown setting 'codec' under [conversion]"),
        ('[conversion]\nformat = "mp3"\n', 'format should be "aac", or "alac"'),
        ('[conversion]\nformat = ["aac"]\n', 'format should be "aac", or "alac"'),
        ("[conversion]\nbitrate = 15\n", "bitrate should be a number from 16 to 320"),
        ("[conversion]\nbitrate = 321\n", "bitrate should be a number"),
        ('[conversion]\nbitrate = "256"\n', "bitrate should be a number"),
        ("[conversion]\nbitrate = true\n", "bitrate should be a number"),
    ],
)
def test_mistakes(
    config_file: Path,
    fake_ipod: Path,
    song: Path,
    text: str,
    message: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A mistake names the file, and stops `gonk add` before it changes the iPod."""
    config_file.write_bytes(text.encode(errors="surrogateescape"))
    before = files_in(fake_ipod)
    assert main(["add", str(fake_ipod), str(song), "--map", "album=a"]) == 1
    error = capsys.readouterr().err
    assert error.startswith(f"gonk: {config_file}: ")
    assert message in error
    assert files_in(fake_ipod) == before


def test_file_that_cannot_be_opened(
    config_file: Path, song: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The error names the file, and isn't mistaken for a missing one."""
    config_file.mkdir()
    assert main(["preview", str(song)]) == 1
    assert str(config_file) in capsys.readouterr().err


def test_other_commands_do_not_read_the_file(config_file: Path, fake_ipod: Path) -> None:
    """A mistake in the file can't keep the user from restoring a backup."""
    config_file.write_text("not TOML")
    (fake_ipod / "iPod_Control/Device/SysInfo").write_text("FirewireGuid: 0x1\n")
    for command in ("ls", "backup", "restore"):
        assert main([command, str(fake_ipod)]) == 0


def test_file_in_the_home_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a usable XDG_CONFIG_HOME, gonk looks in ~/.config."""
    monkeypatch.setenv("XDG_CONFIG_HOME", "relative")
    monkeypatch.setenv("HOME", str(tmp_path))
    path = tmp_path / ".config/gonk/config.toml"
    path.parent.mkdir(parents=True)
    path.write_text('[mapping]\nalbum = "a"\n')
    assert read_config().scripts == {"album": "a"}
