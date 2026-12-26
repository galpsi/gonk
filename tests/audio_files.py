"""Tiny silent audio files, built in code so the repo needs no binary files."""

import struct
from pathlib import Path

from mutagen.ogg import OggPage


def make_flac(path: Path) -> Path:
    """Write a FLAC file that has a header but no audio."""
    # 44.1 kHz, stereo, 16 bits per sample. The lengths and the checksum can be 0.
    audio_format = (44100 << 44) | (1 << 41) | (15 << 36)
    stream_info = struct.pack(">HH6xQ16x", 4096, 4096, audio_format)
    path.write_bytes(b"fLaC" + b"\x80" + len(stream_info).to_bytes(3, "big") + stream_info)
    return path


def make_mp3(path: Path) -> Path:
    """Write an MP3 file with a few silent frames."""
    frame = b"\xff\xfb\x90\x00" + bytes(413)
    path.write_bytes(frame * 5)
    return path


def make_m4a(path: Path) -> Path:
    """Write an M4A file that describes an audio track but has no audio."""
    media_header = _atom(b"mdhd", struct.pack(">4x4x4xII4x", 44100, 0))
    handler = _atom(b"hdlr", bytes(8) + b"soun" + bytes(13))
    track = _atom(b"trak", _atom(b"mdia", media_header + handler))
    path.write_bytes(_atom(b"ftyp", b"M4A " + bytes(4)) + _atom(b"moov", track))
    return path


def make_vorbis(path: Path) -> Path:
    """Write an Ogg Vorbis file that has headers but no audio."""
    audio_format = struct.pack("<IBI12xBB", 0, 2, 44100, 0xB8, 1)
    # An empty program name and no tags, and then a bit that must be set.
    comments = bytes(8) + b"\x01"
    headers = [b"\x01vorbis" + audio_format, b"\x03vorbis" + comments, b"\x05vorbis"]
    return _write_ogg(path, headers)


def make_opus(path: Path) -> Path:
    """Write an Ogg Opus file that has headers but no audio."""
    audio_format = struct.pack("<BBHIHB", 1, 2, 0, 48000, 0, 0)
    return _write_ogg(path, [b"OpusHead" + audio_format, b"OpusTags" + bytes(8)])


def _write_ogg(path: Path, headers: list[bytes]) -> Path:
    """Write the first header on its own page and the others on a second one, as Ogg requires."""
    first, second = OggPage(), OggPage()
    first.first = True
    first.packets = headers[:1]
    second.sequence = 1
    second.packets = headers[1:]
    second.last = True
    path.write_bytes(first.write() + second.write())
    return path


def _atom(name: bytes, data: bytes) -> bytes:
    """Return an MP4 atom: its size, its name and its data."""
    return struct.pack(">I", len(data) + 8) + name + data
