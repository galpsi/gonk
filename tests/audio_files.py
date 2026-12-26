"""Tiny silent audio files, built in code so the repo needs no binary files."""

import struct
from pathlib import Path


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


def _atom(name: bytes, data: bytes) -> bytes:
    """Return an MP4 atom: its size, its name and its data."""
    return struct.pack(">I", len(data) + 8) + name + data
