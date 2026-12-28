"""Tiny audio files, built in code so the repo needs no binary files."""

import struct
import subprocess
from pathlib import Path

from mutagen.ogg import OggPage


def make_flac(path: Path) -> Path:
    """Write a FLAC file that has a header but no audio."""
    # 44.1 kHz, stereo, 16 bits per sample. The lengths and the checksum can be 0.
    audio_format = (44100 << 44) | (1 << 41) | (15 << 36)
    stream_info = struct.pack(">HH6xQ16x", 4096, 4096, audio_format)
    path.write_bytes(b"fLaC" + b"\x80" + len(stream_info).to_bytes(3, "big") + stream_info)
    return path


def make_mp3(path: Path, layer: int = 3) -> Path:
    """Write an MP3 file with a few silent frames."""
    second_byte = 0xFB if layer == 3 else 0xFD
    frame = bytes([0xFF, second_byte, 0x90, 0]) + bytes(413 if layer == 3 else 518)
    path.write_bytes(frame * 5)
    return path


def make_m4a(
    path: Path,
    *,
    seconds: int = 0,
    codec: str = "aac",
    sample_rate: int = 44100,
    bits: int = 16,
    channels: int = 2,
    aac_type: int = 2,
    has_video: bool = False,
) -> Path:
    """Write an M4A file that describes an audio track but has no audio."""
    media_header = _atom(b"mdhd", struct.pack(">4x4x4xII4x", 44100, 44100 * seconds))
    handler = _atom(b"hdlr", bytes(8) + b"soun" + bytes(13))
    if codec == "alac":
        settings = struct.pack(">4xI5BBH4xII", 4096, 0, bits, 0, 0, 0, channels, 0, 0, sample_rate)
        details = _atom(b"alac", settings)
    else:
        rates = {44100: 4, 48000: 3, 96000: 0}
        audio_type = (aac_type << 11 | rates[sample_rate] << 7 | channels << 3).to_bytes(2, "big")
        decoder = struct.pack(">BB3xII", 0x40, 0x15, 128000, 128000) + b"\x05\x02" + audio_type
        stream = b"\0\0\0\x04" + bytes([len(decoder)]) + decoder + b"\x06\x01\x02"
        details = _atom(b"esds", bytes(4) + b"\x03" + bytes([len(stream)]) + stream)
    entry = struct.pack(">6xH8xHH4xI", 1, 2, 16, 44100 << 16) + details
    name = b"alac" if codec == "alac" else b"mp4a"
    descriptions = _atom(b"stsd", bytes(4) + struct.pack(">I", 1) + _atom(name, entry))
    table = _atom(b"minf", _atom(b"stbl", descriptions))
    track = _atom(b"trak", _atom(b"mdia", media_header + handler + table))
    if has_video:
        track += _atom(b"trak", _atom(b"mdia", _atom(b"hdlr", bytes(8) + b"vide" + bytes(13))))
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


def make_noise(path: Path, *options: str, seconds: int = 1, rate: int = 44100) -> Path:
    """Write a file with quiet noise, using ffmpeg. The name's extension chooses the format."""
    noise = f"anoisesrc=duration={seconds}:sample_rate={rate}:amplitude=0.3:seed=1"
    command = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", noise, *options, str(path)]
    subprocess.run(command, check=True)
    return path
