"""Read what an iPod needs to know about a music file besides its tags."""

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

import mutagen
from mutagen.mp3 import MP3, BitrateMode
from mutagen.mp4 import MP4
from mutagen.mp4._atom import Atoms

from gonk.device import MAX_BITS_PER_SAMPLE, MAX_CHANNELS, MAX_SAMPLE_RATE
from gonk.errors import GonkError
from gonk.types import StrPath


class AudioFormat(Enum):
    """A format that iPods play, with the name for it that iTunes puts in the database."""

    MP3 = "MPEG audio file"
    AAC = "AAC audio file"
    ALAC = "Apple Lossless audio file"

    @property
    def suffix(self) -> str:
        """The file name extension that iPods expect."""
        return ".mp3" if self is AudioFormat.MP3 else ".m4a"


class AudioError(GonkError):
    """An iPod can't play a file, or the file couldn't be read."""


@dataclass(frozen=True)
class AudioDetails:
    """The technical details of a music file. `modified` is in seconds since 1970."""

    format: AudioFormat
    length_ms: int
    bitrate_kbps: int
    is_variable_bitrate: bool
    sample_rate: int
    size_bytes: int
    modified: int


def read_audio(path: StrPath) -> AudioDetails:
    """Read the details of a music file. Raises `AudioError` if an iPod can't play it."""
    try:
        audio = mutagen.File(path)
        status = Path(path).stat()
        has_video = isinstance(audio, MP4) and _has_video(path)
    except Exception as error:
        # Damaged files can make mutagen raise almost anything, not only MutagenError.
        raise AudioError(f"Could not read the file: {error}") from error
    audio_format = _detect_format(audio)
    if has_video:
        raise AudioError("gonk doesn't add files with video")
    info = audio.info
    if info.sample_rate > MAX_SAMPLE_RATE:
        raise AudioError(f"iPods can't play {info.sample_rate} Hz, only up to {MAX_SAMPLE_RATE} Hz")
    if info.channels > MAX_CHANNELS:
        raise AudioError(f"iPods can't play {info.channels} channels, only mono and stereo")
    if audio_format is AudioFormat.ALAC and info.bits_per_sample > MAX_BITS_PER_SAMPLE:
        raise AudioError(f"gonk only adds {MAX_BITS_PER_SAMPLE}-bit Apple Lossless files")
    if info.length <= 0:
        raise AudioError("The file has no audio")
    return AudioDetails(
        format=audio_format,
        length_ms=round(info.length * 1000),
        bitrate_kbps=round(info.bitrate / 1000),
        is_variable_bitrate=(
            audio_format is AudioFormat.MP3
            and info.bitrate_mode in (BitrateMode.VBR, BitrateMode.ABR)
        ),
        sample_rate=info.sample_rate,
        size_bytes=status.st_size,
        modified=int(status.st_mtime),
    )


def read_length_ms(path: StrPath) -> int:
    """Read how long a music file is, even if gonk can't add it. Raises `AudioError` if it can't."""
    try:
        audio = mutagen.File(path)
    except Exception as error:
        # Damaged files can make mutagen raise almost anything, not only MutagenError.
        raise AudioError(f"Could not read the file: {error}") from error
    if audio is None or audio.info.length <= 0:
        raise AudioError("The file has no audio, or doesn't say how long it is")
    length_ms: int = round(audio.info.length * 1000)
    return length_ms


def _has_video(path: StrPath) -> bool:
    """Return whether an MP4 file has a video track. mutagen only describes the audio."""
    with open(path, "rb") as file:
        tracks = Atoms(file)[b"moov"].findall(b"trak")
        # A handler starts with 8 other bytes, and then says what kind of track this is.
        return any(track[b"mdia", b"hdlr"].read(file)[1][8:12] == b"vide" for track in tracks)


def _detect_format(audio: Any) -> AudioFormat:
    """Return the format of an open file, or raise `AudioError` if iPods don't play it."""
    if isinstance(audio, MP3) and audio.info.layer == 3:
        return AudioFormat.MP3
    # Audiobooks (.m4b) need other settings, and .mp4 and .m4v files are usually videos.
    if isinstance(audio, MP4) and Path(audio.filename).suffix.lower() == ".m4a":
        if audio.info.codec == "mp4a.40.2":
            return AudioFormat.AAC
        if audio.info.codec == "alac":
            return AudioFormat.ALAC
    raise AudioError(
        "gonk can only add MP3, FLAC, Ogg Vorbis and Opus files, "
        "and M4A files with AAC (LC) or Apple Lossless"
    )
