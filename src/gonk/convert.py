"""Convert music that iPods can't play, with ffmpeg.

ADR 0005 explains the settings.
"""

import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import mutagen
from mutagen.flac import FLAC
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis

from gonk.audio import AudioError, AudioFormat, read_audio
from gonk.device import MAX_CHANNELS, MAX_SAMPLE_RATE
from gonk.errors import GonkError
from gonk.types import StrPath

# Old iPods crackle when ffmpeg's encoder uses these features.
PLAIN_AAC = ["-aac_pns", "0", "-aac_is", "0", "-aac_tns", "0"]
# Encoders add a little silence, less than this.
LENGTH_TOLERANCE_MS = 200


class ConvertError(GonkError):
    """A music file couldn't be converted."""


@dataclass(frozen=True)
class Conversion:
    """What to convert music to. `bitrate_kbps` is only for AAC."""

    format: AudioFormat = AudioFormat.AAC
    bitrate_kbps: int = 256


@dataclass(frozen=True)
class Original:
    """The details of a music file that has to be converted."""

    length_ms: int
    sample_rate: int
    channels: int


def read_original(path: StrPath) -> Original | None:
    """Read a FLAC, Ogg Vorbis or Opus file, or return None if it is anything else."""
    try:
        audio = mutagen.File(path)
    except Exception as error:
        # Damaged files can make mutagen raise almost anything, not only MutagenError.
        raise ConvertError(f"{os.fspath(path)}: Could not read the file: {error}") from error
    if not isinstance(audio, (FLAC, OggVorbis, OggOpus)):
        return None
    if audio.info.length <= 0:
        raise ConvertError(f"{os.fspath(path)}: The file has no audio, or doesn't say how long")
    return Original(
        length_ms=round(audio.info.length * 1000),
        # Opus always plays at 48 kHz, so mutagen doesn't give a rate.
        sample_rate=48000 if isinstance(audio, OggOpus) else audio.info.sample_rate,
        channels=audio.info.channels,
    )


def check_ffmpeg() -> None:
    """Raise `ConvertError` if ffmpeg isn't installed."""
    if not shutil.which("ffmpeg"):
        raise ConvertError("gonk needs ffmpeg to convert FLAC and Ogg files. Please install it")


def convert_all(
    originals: dict[str, Original], folder: Path, conversion: Conversion
) -> dict[str, Path]:
    """Convert music files into a folder, several at once. Returns the new file for each one.

    Raises `ConvertError` at the first failure, without starting on the files that are left.
    """
    check_ffmpeg()
    targets = {
        source: folder / f"{number}{conversion.format.suffix}"
        for number, source in enumerate(originals)
    }
    with ThreadPoolExecutor(max_workers=os.cpu_count()) as pool:
        tasks = [
            pool.submit(_convert, source, original, targets[source], conversion)
            for source, original in originals.items()
        ]
        try:
            for task in tasks:
                task.result()
        except BaseException:
            pool.shutdown(cancel_futures=True)
            raise
    return targets


def _convert(source: str, original: Original, target: Path, conversion: Conversion) -> None:
    """Convert one music file, and check the result."""
    result = subprocess.run(
        _command(source, original, target, conversion),
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    # ffmpeg can report success for a damaged Ogg file, although it prints an error.
    if result.returncode or result.stderr:
        raise ConvertError(f"{source}: Could not convert the file: {_first_error(result.stderr)}")
    try:
        length_ms = read_audio(target).length_ms
    except AudioError as error:
        raise ConvertError(f"{source}: The converted file is wrong: {error}") from error
    if abs(length_ms - original.length_ms) > LENGTH_TOLERANCE_MS:
        raise ConvertError(
            f"{source}: The file should be {original.length_ms / 1000:.1f} seconds long, "
            f"but the converted file has {length_ms / 1000:.1f}. It may be damaged"
        )


def _command(
    source: str, original: Original, target: Path, conversion: Conversion
) -> list[str | Path]:
    """Return the ffmpeg command for one music file."""
    # Without "file:", ffmpeg takes a name with a colon for a web address.
    command: list[str | Path] = ["ffmpeg", "-nostdin", "-v", "error", "-xerror"]
    command += ["-i", f"file:{source}"]
    # Only the sound: cover art would be a video track, and chapters a text track.
    command += ["-map", "0:a:0", "-map_chapters", "-1"]
    if filters := _filters(original, conversion.format):
        command += ["-af", ",".join(filters)]
    if conversion.format is AudioFormat.ALAC:
        command += ["-c:a", "alac"]
    else:
        command += ["-c:a", "aac", "-b:a", f"{conversion.bitrate_kbps}k", *PLAIN_AAC]
    return [*command, target]


def _filters(original: Original, audio_format: AudioFormat) -> list[str]:
    """Return the ffmpeg filters that turn the sound into what iPods play."""
    filters = []
    if original.channels > MAX_CHANNELS:
        filters.append("aformat=channel_layouts=stereo")
    if original.sample_rate > MAX_SAMPLE_RATE:
        # 88.2 and 176.4 kHz divide evenly into 44.1 kHz.
        rate = 44100 if original.sample_rate % 44100 == 0 else 48000
        filters.append(f"aresample={rate}")
    if audio_format is AudioFormat.ALAC:
        # Dither hides the rounding from 24 to 16 bits. 16-bit sound stays exactly the same.
        filters.append("aresample=osf=s16p:dither_method=triangular")
    return filters


def _first_error(output: str) -> str:
    """Return ffmpeg's first message, without the names of its parts in brackets."""
    first = output.strip().partition("\n")[0]
    return re.sub(r"^(\[[^]]*\] )+", "", first) or "ffmpeg stopped without a message"
