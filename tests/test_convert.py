import base64
import os
import subprocess
from pathlib import Path
from typing import Any

import mutagen
import pytest
from audio_files import make_flac, make_m4a, make_mp3, make_noise
from mutagen.flac import Picture
from mutagen.mp4 import MP4

from gonk.audio import AudioFormat, read_audio
from gonk.convert import (
    Conversion,
    ConvertError,
    Original,
    convert_files,
    estimate_converted_details,
    read_original,
)

AAC = Conversion()
ALAC = Conversion(AudioFormat.ALAC)


def convert_one(source: Path, folder: Path, conversion: Conversion = AAC) -> Path:
    """Convert one file, and return the new one."""
    folder.mkdir()
    original = read_original(source)
    assert original
    return convert_files({str(source): original}, folder, conversion)[str(source)]


def samples(path: Path) -> bytes:
    """Return a file's sound as 16-bit samples."""
    command = ["ffmpeg", "-v", "error", "-i", str(path), "-f", "s16le", "-"]
    return subprocess.run(command, check=True, capture_output=True).stdout


@pytest.mark.parametrize("name", ["a.flac", "a.ogg", "a.opus"])
def test_formats(tmp_path: Path, name: str) -> None:
    """FLAC, Ogg Vorbis and Opus become AAC, and the original stays the same."""
    codec = {"a.ogg": ["-c:a", "libvorbis"]}.get(name, [])
    source = make_noise(tmp_path / name, "-ac", "2", *codec, seconds=2)
    before = source.read_bytes()
    details = read_audio(convert_one(source, tmp_path / "out"))
    assert details.format is AudioFormat.AAC
    assert details.length_ms == pytest.approx(2000, abs=50)
    assert details.bitrate_kbps == pytest.approx(256, rel=0.1)
    assert source.read_bytes() == before


def test_bitrate(tmp_path: Path) -> None:
    """The bitrate can be changed."""
    source = make_noise(tmp_path / "a.flac", "-ac", "2", seconds=2)
    new = convert_one(source, tmp_path / "out", Conversion(bitrate_kbps=160))
    assert read_audio(new).bitrate_kbps == pytest.approx(160, rel=0.1)


def test_features_that_crackle_are_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Old iPods play these features of ffmpeg's encoder badly."""
    source = make_noise(tmp_path / "a.flac")
    commands: list[list[Any]] = []
    run = subprocess.run

    def record(command: list[Any], **options: Any) -> Any:
        """Keep the command, and run it."""
        commands.append(command)
        return run(command, **options)

    monkeypatch.setattr(subprocess, "run", record)
    convert_one(source, tmp_path / "out")
    [command] = commands
    for feature in ("-aac_pns", "-aac_is", "-aac_tns"):
        assert command[command.index(feature) + 1] == "0"


def test_apple_lossless_keeps_the_sound(tmp_path: Path) -> None:
    """16-bit sound is the same after converting."""
    source = make_noise(tmp_path / "a.flac", "-ac", "2", "-sample_fmt", "s16")
    new = convert_one(source, tmp_path / "out", ALAC)
    assert read_audio(new).format is AudioFormat.ALAC
    assert samples(new) == samples(source)


def test_24_bits_are_dithered(tmp_path: Path) -> None:
    """24-bit sound isn't just cut to 16 bits, which would distort quiet parts."""
    source = make_noise(tmp_path / "a.flac", "-sample_fmt", "s32")
    new = convert_one(source, tmp_path / "out", ALAC)
    # read_audio refuses Apple Lossless with more than 16 bits.
    assert read_audio(new).format is AudioFormat.ALAC
    assert samples(new) != samples(source)


@pytest.mark.parametrize("conversion", [AAC, ALAC])
@pytest.mark.parametrize(
    ("rate", "expected"),
    [(22050, 22050), (48000, 48000), (88200, 44100), (96000, 48000), (176400, 44100)],
)
def test_sample_rates(tmp_path: Path, conversion: Conversion, rate: int, expected: int) -> None:
    """High sample rates come down to one that iPods play."""
    source = make_noise(tmp_path / "a.flac", rate=rate)
    assert read_audio(convert_one(source, tmp_path / "out", conversion)).sample_rate == expected


@pytest.mark.parametrize("conversion", [AAC, ALAC])
@pytest.mark.parametrize(("channels", "expected"), [(1, 1), (2, 2), (6, 2)])
def test_channels(tmp_path: Path, conversion: Conversion, channels: int, expected: int) -> None:
    """Surround sound becomes stereo, and mono stays mono."""
    source = make_noise(tmp_path / "a.flac", "-ac", str(channels))
    new = convert_one(source, tmp_path / "out", conversion)
    assert MP4(new).info.channels == expected


def test_only_the_sound_is_kept(tmp_path: Path) -> None:
    """Cover art and chapters would give the file tracks that iPods don't expect."""
    chapters = tmp_path / "chapters.txt"
    chapters.write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1\nSTART=0\nEND=1\ntitle=One\n")
    cover = ["-f", "lavfi", "-i", "color=size=16x16:rate=1:duration=1", "-map", "0", "-map", "1"]
    cover += ["-c:v", "png", "-disposition:v", "attached_pic"]
    with_cover = make_noise(tmp_path / "a.flac", *cover)
    with_chapters = make_noise(tmp_path / "b.opus", "-i", str(chapters), "-map_chapters", "1")
    for number, source in enumerate([with_cover, with_chapters]):
        new = convert_one(source, tmp_path / f"out{number}")
        command = ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0"]
        tracks = subprocess.run([*command, new], check=True, capture_output=True, text=True).stdout
        assert tracks.split() == ["audio"]


@pytest.mark.parametrize("name", ["-a.flac", "1:2.flac", "50%d.flac", "é\udcff.flac"])
def test_unusual_names(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    """ffmpeg doesn't take a file name for an option, a web address or a pattern."""
    monkeypatch.chdir(tmp_path)
    make_noise(tmp_path / "a.flac").rename(name)
    assert read_audio(convert_one(Path(name), tmp_path / "out")).length_ms > 900


def test_several_files(tmp_path: Path) -> None:
    """Each file gets its own result, also if the names are the same."""
    originals = {}
    for seconds in (1, 2, 3):
        folder = tmp_path / str(seconds)
        folder.mkdir()
        source = make_noise(folder / "a.flac", seconds=seconds)
        original = read_original(source)
        assert original
        originals[str(source)] = original
    out = tmp_path / "out"
    out.mkdir()
    progress: list[tuple[int, int]] = []
    new = convert_files(originals, out, AAC, lambda done, total: progress.append((done, total)))
    assert progress == [(1, 3), (2, 3), (3, 3)]
    lengths = [round(read_audio(path).length_ms / 1000) for path in new.values()]
    assert (list(new), lengths) == (list(originals), [1, 2, 3])


@pytest.mark.parametrize("name", ["a.flac", "a.ogg", "a.opus"])
def test_damaged_file(tmp_path: Path, name: str) -> None:
    """A gap in the middle stops the conversion, even if ffmpeg reports success."""
    codec = {"a.ogg": ["-c:a", "libvorbis"]}.get(name, [])
    source = make_noise(tmp_path / name, *codec, seconds=3)
    data = bytearray(source.read_bytes())
    middle = len(data) // 2
    data[middle : middle + 400] = bytes(400)
    source.write_bytes(data)
    with pytest.raises(ConvertError, match=f"{name}: Could not convert the file: [^\\[]"):
        convert_one(source, tmp_path / "out")


def test_one_wrong_byte(tmp_path: Path) -> None:
    """FLAC files have checksums, so even damage that ffmpeg can play is noticed."""
    source = make_noise(tmp_path / "a.flac", seconds=3)
    good = source.read_bytes()
    for place in range(len(good) // 4, len(good), len(good) // 8):
        source.write_bytes(good[:place] + bytes([good[place] ^ 1]) + good[place + 1 :])
        with pytest.raises(ConvertError, match="Could not convert the file"):
            convert_one(source, tmp_path / str(place))


@pytest.mark.parametrize("name", ["a.flac", "a.ogg"])
def test_faulty_cover_art(tmp_path: Path, name: str) -> None:
    """ffmpeg complains about a JPEG that is labelled as a PNG, but the sound is fine."""
    codec = ["-c:a", "libvorbis"] if name == "a.ogg" else []
    source = make_noise(tmp_path / name, *codec)
    cover = Picture()
    cover.mime = "image/png"
    cover.data = b"\xff\xd8\xff\xe0" + bytes(100)
    audio = mutagen.File(source)
    if name == "a.flac":
        audio.add_picture(cover)
    else:
        audio["metadata_block_picture"] = [base64.b64encode(cover.write()).decode()]
    audio.save()
    assert read_audio(convert_one(source, tmp_path / "out")).length_ms > 900


def test_file_that_is_cut_short(tmp_path: Path) -> None:
    """A FLAC says how long it should be, so missing sound is noticed."""
    source = make_noise(tmp_path / "a.flac", seconds=3)
    source.write_bytes(source.read_bytes()[:-20_000])
    with pytest.raises(ConvertError, match=r"a\.flac"):
        convert_one(source, tmp_path / "out")


def test_wrong_length(tmp_path: Path) -> None:
    """The length is compared, in case ffmpeg doesn't notice that sound is missing."""
    source = make_noise(tmp_path / "a.flac")
    original = Original(length_ms=5000, sample_rate=44100, channels=1, is_flac=True)
    with pytest.raises(ConvertError, match=r"should be 5\.0 seconds long, but .* has 1\.0"):
        convert_files({str(source): original}, tmp_path, AAC)


def test_failure_stops_the_rest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A long list doesn't keep converting after a file has failed."""
    monkeypatch.setattr(os, "cpu_count", lambda: 1)
    original = Original(length_ms=1000, sample_rate=44100, channels=1, is_flac=True)
    good = [str(make_noise(tmp_path / f"{number}.flac")) for number in range(5)]
    sources = ["missing.flac", *good]
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(ConvertError, match=r"missing\.flac: .*No such file"):
        convert_files(dict.fromkeys(sources, original), out, AAC)
    # One more may have started before the failure was noticed.
    assert len(list(out.iterdir())) <= 1


def test_no_ffmpeg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The message says what is missing."""
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(ConvertError, match="gonk needs ffmpeg"):
        convert_files({"a.flac": Original(1000, 44100, 2, is_flac=True)}, tmp_path, AAC)


def test_files_that_need_no_conversion(tmp_path: Path) -> None:
    """MP3 and M4A files are for `read_audio`, and so is everything unknown."""
    text = tmp_path / "a.txt"
    text.write_text("not music")
    for path in (make_mp3(tmp_path / "a.mp3"), make_m4a(tmp_path / "a.m4a", seconds=3), text):
        assert read_original(path) is None


def test_originals_that_cannot_be_read(tmp_path: Path) -> None:
    """Damaged and empty files give an error, not a crash."""
    with pytest.raises(ConvertError, match="Could not read the file"):
        read_original(tmp_path / "no.flac")
    with pytest.raises(ConvertError, match="The file has no audio"):
        read_original(make_flac(tmp_path / "a.flac"))


@pytest.mark.parametrize("conversion", [AAC, ALAC])
@pytest.mark.parametrize(
    ("name", "channels", "rate", "volume"),
    [
        ("loud.flac", 2, 44100, 1),
        ("quiet.flac", 2, 44100, 0.01),
        ("high.flac", 2, 96000, 1),
        ("speech.flac", 1, 22050, 1),
        ("loud.ogg", 2, 44100, 1),
    ],
)
def test_estimate(
    tmp_path: Path, conversion: Conversion, name: str, channels: int, rate: int, volume: float
) -> None:
    """The estimate has the right details, and a size that is close enough to plan with."""
    options = ["-ac", str(channels), "-af", f"volume={volume}"]
    options += ["-c:a", "libvorbis"] if name == "loud.ogg" else ["-sample_fmt", "s16"]
    source = make_noise(tmp_path / name, *options, seconds=5, rate=rate)
    original = read_original(source)
    assert original
    guess = estimate_converted_details(source, original, conversion)
    real = read_audio(convert_one(source, tmp_path / "out", conversion))
    assert (guess.format, guess.sample_rate) == (real.format, real.sample_rate)
    assert guess.modified == int(source.stat().st_mtime)
    assert guess.size_bytes == pytest.approx(real.size_bytes, rel=0.6)
