"""FLAC without the external `flac` program. SpeechRecognition ships an Intel
one for macOS, which Apple silicon can run only when Rosetta is installed."""
from __future__ import annotations

import hashlib
import platform
import shutil
import struct
import sys

import speech_recognition as sr

_BLOCK = 4096


def _table(width: int, poly: int) -> list[int]:
    top, mask = 1 << (width - 1), (1 << width) - 1
    table = []
    for value in range(256):
        crc = value << (width - 8)
        for _ in range(8):
            crc = ((crc << 1) ^ poly if crc & top else crc << 1) & mask
        table.append(crc)
    return table


_CRC8 = _table(8, 0x07)
_CRC16 = _table(16, 0x8005)


def _crc8(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc = _CRC8[crc ^ byte]
    return crc


def _crc16(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc = ((crc << 8) & 0xFFFF) ^ _CRC16[(crc >> 8) ^ byte]
    return crc


def encode(pcm: bytes, rate: int) -> bytes:
    """16-bit little-endian mono samples as an uncompressed FLAC stream."""
    pcm = pcm[: len(pcm) // 2 * 2]
    total = len(pcm) // 2
    packed = (rate << 44) | (15 << 36) | total
    info = struct.pack(">HH", _BLOCK, _BLOCK) + bytes(6) + packed.to_bytes(8, "big") + hashlib.md5(pcm).digest()
    out = bytearray(b"fLaC\x80" + len(info).to_bytes(3, "big") + info)
    for number, start in enumerate(range(0, total, _BLOCK)):
        block = pcm[start * 2:(start + _BLOCK) * 2]
        count = len(block) // 2
        header = b"\xff\xf8" + (b"\xc0" if count == _BLOCK else b"\x70") + b"\x08" + chr(number).encode("utf-8")
        if count != _BLOCK:
            header += struct.pack(">H", count - 1)
        samples = bytearray(len(block))
        samples[0::2], samples[1::2] = block[1::2], block[0::2]
        frame = header + bytes([_crc8(header)]) + b"\x02" + samples
        out += frame + struct.pack(">H", _crc16(frame))
    return bytes(out)


def needed() -> bool:
    return sys.platform == "darwin" and platform.machine() == "arm64" and shutil.which("flac") is None


class _PureFlacAudio(sr.AudioData):
    def get_flac_data(self, convert_rate=None, convert_width=None):
        return encode(self.get_raw_data(convert_rate, 2), convert_rate or self.sample_rate)


def portable(audio: sr.AudioData) -> sr.AudioData:
    """The same audio, able to become FLAC on this machine."""
    if not needed():
        return audio
    return _PureFlacAudio(audio.frame_data, audio.sample_rate, audio.sample_width)
