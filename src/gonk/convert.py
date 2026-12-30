"""Convert music that iPods can't play, with ffmpeg.

ADR 0005 explains the settings.
"""

import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

import mutagen
from mutagen.flac import FLAC
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis

from gonk.audio import AudioDetails, AudioError, AudioFormat, read_audio
from gonk.device import MAX_BITS_PER_SAMPLE, MAX_CHANNELS, MAX_SAMPLE_RATE
from gonk.errors import GonkError
from gonk.types import Progress, StrPath

# Old iPods crackle when ffmpeg's encoder uses these features.
PLAIN_AAC = ["-aac_pns", "0", "-aac_is", "0", "-aac_tns", "0"]
# Encoders add a little silence, less than this.
LENGTH_TOLERANCE_MS = 200
# Apple Lossless files of loud music are about two thirds as large as the uncompressed sound.
LOSSLESS_RATIO = 0.67
# AAC allows at most this much for each channel. ffmpeg lowers a bitrate that is too high.
MAX_AAC_BITS_PER_SAMPLE = 6


class ConvertError(GonkError):
    """A music file couldn't be converted."""


@dataclass(frozen=True)
class Conversion:
    """What to convert music to. `bitrate_kbps` is only for AAC."""

    format: AudioFormat = AudioFormat.AAC
    bitrate_kbps: int = 256


DEFAULT_CONVERSION = Conversion()


@dataclass(frozen=True)
class Original:
    """The details of a music file that has to be converted."""

    length_ms: int
    sample_rate: int
    channels: int
    is_flac: bool


def read_original(path: StrPath) -> Original | None:
    """Read a FLAC, Ogg Vorbis or Opus file, or return None if it is anything else."""
    try:
        audio = mutagen.File(path)
    except Exception as error:
        # Damaged files can make mutagen raise almost anything, not only MutagenError.
        raise ConvertError(f"Could not read the file: {error}") from error
    if not isinstance(audio, (FLAC, OggVorbis, OggOpus)):
        return None
    if audio.info.length <= 0:
        raise ConvertError("The file has no audio, or doesn't say how long it is")
    return Original(
        length_ms=round(audio.info.length * 1000),
        # Opus always plays at 48 kHz, so mutagen doesn't give a rate.
        sample_rate=48000 if isinstance(audio, OggOpus) else audio.info.sample_rate,
        channels=audio.info.channels,
        is_flac=isinstance(audio, FLAC),
    )


def estimate_converted_details(
    path: StrPath, original: Original, conversion: Conversion
) -> AudioDetails:
    """Return what a file's details would be after converting it. The size is only a guess."""
    status = Path(path).stat()
    rate = _output_sample_rate(original)
    samples_per_second = rate * min(original.channels, MAX_CHANNELS)
    if conversion.format is AudioFormat.ALAC:
        bitrate = samples_per_second * MAX_BITS_PER_SAMPLE * LOSSLESS_RATIO / 1000
    else:
        most = samples_per_second * MAX_AAC_BITS_PER_SAMPLE / 1000
        bitrate = min(conversion.bitrate_kbps, most)
    size = round(original.length_ms * bitrate / 8)
    if conversion.format is AudioFormat.ALAC and original.is_flac:
        # Both formats compress about equally well, so quiet music takes less.
        size = min(size, status.st_size)
    return AudioDetails(
        format=conversion.format,
        length_ms=original.length_ms,
        bitrate_kbps=round(bitrate),
        is_variable_bitrate=False,
        sample_rate=rate,
        size_bytes=size,
        modified=int(status.st_mtime),
    )


def check_ffmpeg() -> None:
    """Raise `ConvertError` if ffmpeg isn't installed."""
    if not shutil.which("ffmpeg"):
        raise ConvertError("gonk needs ffmpeg to convert FLAC and Ogg files. Please install it")


def convert_files(
    originals: dict[str, Original],
    folder: Path,
    conversion: Conversion,
    progress: Progress | None = None,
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
            pool.submit(_convert_file, source, original, targets[source], conversion)
            for source, original in originals.items()
        ]
        try:
            for done, task in enumerate(as_completed(tasks), start=1):
                task.result()
                if progress:
                    progress(done, len(tasks))
        except BaseException:
            pool.shutdown(cancel_futures=True)
            raise
    return targets


def _convert_file(source: str, original: Original, target: Path, conversion: Conversion) -> None:
    """Convert one music file, and check the result."""
    result = subprocess.run(
        _ffmpeg_command(source, original, target, conversion),
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    # For a damaged Ogg file, ffmpeg prints this but reports success. Other messages can be about
    # the cover art, which isn't used.
    if result.returncode or "CRC mismatch" in result.stderr:
        raise ConvertError(
            f"{source}: Could not convert the file: {_first_ffmpeg_error(result.stderr)}"
        )
    try:
        length_ms = read_audio(target).length_ms
    except AudioError as error:
        raise ConvertError(f"{source}: The converted file is wrong: {error}") from error
    if abs(length_ms - original.length_ms) > LENGTH_TOLERANCE_MS:
        raise ConvertError(
            f"{source}: The file should be {original.length_ms / 1000:.1f} seconds long, "
            f"but the converted file has {length_ms / 1000:.1f}. It may be damaged"
        )


def _ffmpeg_command(
    source: str, original: Original, target: Path, conversion: Conversion
) -> list[str | Path]:
    """Return the ffmpeg command for one music file."""
    command: list[str | Path] = ["ffmpeg", "-nostdin", "-v", "error", "-xerror"]
    # Without the checksums, ffmpeg plays over some of the damage in a FLAC file.
    command += ["-err_detect", "crccheck+explode"]
    # Without "file:", ffmpeg takes a name with a colon for a web address.
    command += ["-i", f"file:{source}"]
    # Only the sound: cover art would be a video track, and chapters a text track.
    command += ["-map", "0:a:0", "-map_chapters", "-1"]
    if filters := _ffmpeg_filters(original, conversion.format):
        command += ["-af", ",".join(filters)]
    if conversion.format is AudioFormat.ALAC:
        command += ["-c:a", "alac"]
    else:
        command += ["-c:a", "aac", "-b:a", f"{conversion.bitrate_kbps}k", *PLAIN_AAC]
    return [*command, target]


def _ffmpeg_filters(original: Original, audio_format: AudioFormat) -> list[str]:
    """Return the ffmpeg filters that turn the sound into what iPods play."""
    filters = []
    if original.channels > MAX_CHANNELS:
        filters.append("aformat=channel_layouts=stereo")
    if original.sample_rate > MAX_SAMPLE_RATE:
        filters.append(f"aresample={_output_sample_rate(original)}")
    if audio_format is AudioFormat.ALAC:
        # Dither hides the rounding from 24 to 16 bits. 16-bit sound stays exactly the same.
        filters.append("aresample=osf=s16p:dither_method=triangular")
    return filters


def _output_sample_rate(original: Original) -> int:
    """Return the sample rate after converting. Rates that iPods play stay the same."""
    if original.sample_rate <= MAX_SAMPLE_RATE:
        return original.sample_rate
    # 88.2 and 176.4 kHz divide evenly into 44.1 kHz.
    return 44100 if original.sample_rate % 44100 == 0 else 48000


def _first_ffmpeg_error(output: str) -> str:
    """Return ffmpeg's first message, without the names of its parts in brackets."""
    first = output.strip().partition("\n")[0]
    return re.sub(r"^(\[[^]]*\] )+", "", first) or "ffmpeg stopped without a message"
