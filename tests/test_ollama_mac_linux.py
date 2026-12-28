from __future__ import annotations

import hashlib
import io
import subprocess
import tarfile
from pathlib import Path

import pytest

from nikki.ai import ollama_manager as om


class _Download:
    def __init__(self, body: bytes):
        self.body = body
        self.headers = {"content-length": str(len(body))}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size):
        for i in range(0, len(self.body), 1 << 12):
            yield self.body[i : i + (1 << 12)]


@pytest.fixture
def system(monkeypatch, tmp_path):
    import nikki.core.config as config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(om.shutil, "which", lambda name: None)
    monkeypatch.setattr(om.Path, "home", staticmethod(lambda: tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.delenv("ProgramFiles", raising=False)

    def use(platform: str, body: bytes = b"zip"):
        monkeypatch.setattr(om.sys, "platform", platform)
        urls = []
        monkeypatch.setattr(om.requests, "get", lambda url, *a, **k: urls.append(url) or _Download(body))
        monkeypatch.setattr(om, "published_sha256", lambda name: hashlib.sha256(body).hexdigest())
        return urls

    return use


def _tar_zst(members: dict[str, bytes], links: dict[str, str] | None = None) -> bytes:
    import zstandard

    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755
            tar.addfile(info, io.BytesIO(data))
        for name, target in (links or {}).items():
            info = tarfile.TarInfo(name)
            info.type = tarfile.SYMTYPE
            info.linkname = target
            tar.addfile(info)
    return zstandard.ZstdCompressor().compress(raw.getvalue())


def test_mac_finds_ollama_app_in_the_users_applications(system, monkeypatch, tmp_path):
    system("darwin")
    exe = tmp_path / "Applications" / "Ollama.app" / "Contents" / "Resources" / "ollama"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    monkeypatch.setattr(om, "_mac_app_dirs", lambda: [tmp_path / "System", tmp_path / "Applications"])
    assert om.find_ollama_executable() == exe


def test_linux_finds_the_copy_nikki_unpacked(system, tmp_path):
    system("linux")
    exe = tmp_path / "share" / "Nikki" / "ollama" / "bin" / "ollama"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    assert om.find_ollama_executable() == exe


def test_mac_install_unpacks_ollama_app_into_the_users_applications(system, monkeypatch, tmp_path):
    urls = system("darwin")
    found = iter([False, True])
    monkeypatch.setattr(om, "is_installed", lambda: next(found))
    ran = []
    monkeypatch.setattr(om.subprocess, "run", lambda cmd, **kw: ran.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    ok, msg = om.install_ollama()
    assert ok, msg
    archive = tmp_path / "data" / "downloads" / "Ollama-darwin.zip"
    assert urls == [om.OLLAMA_MAC_URL]
    assert ran == [["ditto", "-x", "-k", str(archive), str(tmp_path / "Applications")]]
    assert not archive.exists()


def test_mac_install_reports_a_failed_unpack(system, monkeypatch):
    system("darwin")
    monkeypatch.setattr(om, "is_installed", lambda: False)
    monkeypatch.setattr(
        om.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "ditto: Couldn't read PKZip signature")
    )
    ok, msg = om.install_ollama()
    assert not ok and "PKZip" in msg


def _can_symlink(tmp_path: Path) -> bool:
    try:
        (tmp_path / "probe-link").symlink_to(tmp_path)
        return True
    except OSError:
        return False


def test_linux_install_unpacks_the_release_without_root(system, monkeypatch, tmp_path):
    pytest.importorskip("zstandard")
    links = {"lib/ollama/libggml.so": "libggml.so.1"} if _can_symlink(tmp_path) else {}
    body = _tar_zst({"bin/ollama": b"#!/bin/sh\n", "lib/ollama/libggml.so.1": b"so"}, links)
    urls = system("linux", body)
    monkeypatch.setattr("platform.machine", lambda: "x86_64")
    ok, msg = om.install_ollama()
    assert ok, msg
    home = tmp_path / "share" / "Nikki" / "ollama"
    assert urls == ["https://ollama.com/download/ollama-linux-amd64.tar.zst"]
    assert (home / "bin" / "ollama").read_bytes() == b"#!/bin/sh\n"
    if links:
        assert (home / "lib" / "ollama" / "libggml.so").is_symlink()
    assert om.find_ollama_executable() == home / "bin" / "ollama"
    assert not (tmp_path / "data" / "downloads" / "ollama-linux-amd64.tar.zst").exists()


def test_linux_install_refuses_files_outside_its_folder(system, monkeypatch, tmp_path):
    pytest.importorskip("zstandard")
    system("linux", _tar_zst({"../../escape.sh": b"boom"}))
    monkeypatch.setattr("platform.machine", lambda: "aarch64")
    ok, msg = om.install_ollama()
    assert not ok
    assert not (tmp_path / "escape.sh").exists()
    assert not (tmp_path / "share" / "escape.sh").exists()


def test_linux_install_says_when_there_is_no_build_for_the_cpu(system, monkeypatch):
    urls = system("linux")
    monkeypatch.setattr("platform.machine", lambda: "riscv64")
    ok, msg = om.install_ollama()
    assert not ok and "riscv64" in msg
    assert urls == []


def test_ollama_started_on_mac_or_linux_runs_in_its_own_session(system, monkeypatch, tmp_path):
    system("linux")
    exe = tmp_path / "bin" / "ollama"
    monkeypatch.setattr(om, "find_ollama_executable", lambda: exe)
    running = iter([False, True])
    monkeypatch.setattr(om, "is_running", lambda base=None: next(running))
    monkeypatch.setattr(om.time, "sleep", lambda s: None)
    started = []
    monkeypatch.setattr(om.subprocess, "Popen", lambda cmd, **kw: started.append((cmd, kw)))
    ok, msg = om.start_ollama()
    assert ok, msg
    cmd, kw = started[0]
    assert cmd == [str(exe), "serve"]
    assert kw["start_new_session"] is True and kw["stdout"] is subprocess.DEVNULL
    assert "creationflags" not in kw
