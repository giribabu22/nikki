import importlib.util
import plistlib
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import speech_recognition as sr
from speech_recognition.audio import get_flac_converter

from nikki.interaction import flac_audio

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("mac_bundle_check", ROOT / "scripts" / "ci" / "mac_bundle_check.py")
bundle_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bundle_check)


def _pcm(samples: int) -> bytes:
    return np.random.default_rng(1).integers(-32768, 32767, samples, dtype="<i2").tobytes()


@pytest.mark.skipif(sys.platform == "darwin", reason="the bundled flac program needs Rosetta there")
@pytest.mark.parametrize("samples", [1, 4095, 4096, 4097, 700_000])
def test_the_real_flac_program_reads_back_the_same_audio(tmp_path, samples):
    pcm = _pcm(samples)
    path = tmp_path / "a.flac"
    path.write_bytes(flac_audio.encode(pcm, 16000))
    run = subprocess.run(
        [get_flac_converter(), "-d", "-s", "-c", "--force-raw-format", "--endian=little", "--sign=signed", str(path)],
        capture_output=True, check=False)
    assert run.returncode == 0, run.stderr
    assert run.stdout == pcm


def test_apple_silicon_without_flac_encodes_in_python(monkeypatch):
    audio = sr.AudioData(_pcm(5000), 16000, 2)
    monkeypatch.setattr(flac_audio.sys, "platform", "darwin")
    monkeypatch.setattr(flac_audio.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(flac_audio.shutil, "which", lambda _name: None)
    assert flac_audio.portable(audio).get_flac_data(convert_width=2) == flac_audio.encode(audio.frame_data, 16000)
    monkeypatch.setattr(flac_audio.shutil, "which", lambda name: name)
    assert flac_audio.portable(audio) is audio


def _app(tmp_path, cpu, macos, promised="14.0"):
    app = tmp_path / "Nikki.app"
    (app / "Contents").mkdir(parents=True)
    plist = {"LSMinimumSystemVersion": promised} if promised else {}
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(plist))
    header = b"\xcf\xfa\xed\xfe" + struct.pack("<7I", cpu, 0, 6, 1, 24, 0, 0)
    (app / "Contents" / "lib.dylib").write_bytes(header + struct.pack("<6I", 0x32, 24, 1, macos << 16, 0, 0))
    return app


ARM, INTEL = 0x0100000C, 0x01000007


def test_bundle_check_accepts_what_the_promised_macos_can_run(tmp_path):
    assert bundle_check.check(_app(tmp_path, ARM, 14), "arm64") == []


@pytest.mark.parametrize("cpu, macos, promised, words", [
    (ARM, 26, "14.0", "needs macOS 26.0"),
    (INTEL, 11, "14.0", "is built for x86_64"),
    (ARM, 11, "", "no LSMinimumSystemVersion"),
])
def test_bundle_check_rejects_what_it_cannot(tmp_path, cpu, macos, promised, words):
    errors = bundle_check.check(_app(tmp_path, cpu, macos, promised), "arm64")
    assert len(errors) == 1 and words in errors[0]
