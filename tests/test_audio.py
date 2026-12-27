import os
from pathlib import Path
from typing import Any

import pytest
from audio_files import make_flac, make_m4a, make_mp3, make_vorbis

from gonk.audio import AudioDetails, AudioError, AudioFormat, read_audio


def test_mp3(tmp_path: Path) -> None:
    """The details of an MP3 file come from its frames."""
    path = make_mp3(tmp_path / "a.mp3")
    os.utime(path, (1_000_000_000, 1_000_000_000))
    assert read_audio(path) == AudioDetails(
        format=AudioFormat.MP3,
        length_ms=130,
        bitrate_kbps=128,
        is_variable_bitrate=False,
        sample_rate=44100,
        size_bytes=5 * 417,
        modified=1_000_000_000,
    )


@pytest.mark.parametrize(("codec", "kind"), [("aac", AudioFormat.AAC), ("alac", AudioFormat.ALAC)])
def test_m4a(tmp_path: Path, codec: str, kind: AudioFormat) -> None:
    """M4A files can hold AAC or Apple Lossless, which the iPod needs to know."""
    details = read_audio(make_m4a(tmp_path / "a.m4a", seconds=3, codec=codec, sample_rate=48000))
    assert (details.format, details.length_ms, details.sample_rate) == (kind, 3000, 48000)
    assert not details.is_variable_bitrate


def test_variable_bitrate(tmp_path: Path) -> None:
    """A Xing header marks an MP3 file with a variable bitrate."""
    path = make_mp3(tmp_path / "a.mp3")
    data = bytearray(path.read_bytes())
    # The flags say that frames, bytes and quality follow.
    data[36:56] = b"Xing" + b"".join(n.to_bytes(4, "big") for n in (11, 4, 2085, 50))
    path.write_bytes(data)
    assert read_audio(path).is_variable_bitrate


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"sample_rate": 96000}, "can't play 96000 Hz"),
        ({"codec": "alac", "sample_rate": 96000}, "can't play 96000 Hz"),
        ({"codec": "alac", "channels": 6}, "can't play 6 channels"),
        ({"codec": "alac", "bits": 24}, "only adds 16-bit"),
        ({"aac_type": 1}, "can only add"),
        ({"seconds": 0}, "has no audio"),
        ({"has_video": True}, "doesn't add files with video"),
    ],
)
def test_m4a_that_ipods_cannot_play(tmp_path: Path, options: dict[str, Any], message: str) -> None:
    """Files that the older iPods can't play are refused before they get there."""
    path = make_m4a(tmp_path / "a.m4a", **{"seconds": 3, **options})
    with pytest.raises(AudioError, match=message):
        read_audio(path)


def test_other_formats(tmp_path: Path) -> None:
    """Other formats need converting first, and audiobooks need other settings."""
    for path in (
        make_flac(tmp_path / "a.flac"),
        make_vorbis(tmp_path / "a.ogg"),
        make_mp3(tmp_path / "a.mp2", layer=2),
        make_m4a(tmp_path / "a.m4b", seconds=3),
        make_m4a(tmp_path / "a.mp4", seconds=3),
    ):
        with pytest.raises(AudioError, match="can only add MP3"):
            read_audio(path)


def test_files_that_cannot_be_read(tmp_path: Path) -> None:
    """Missing and unrecognised files give an error, not a crash."""
    with pytest.raises(AudioError, match="Could not read"):
        read_audio(tmp_path / "missing.mp3")
    (tmp_path / "a.mp3").write_text("not music")
    with pytest.raises(AudioError):
        read_audio(tmp_path / "a.mp3")
