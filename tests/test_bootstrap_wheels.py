from __future__ import annotations

import hashlib
import io
import json
import sys
import zipfile

import pytest

from scripts import bootstrap_dependencies as bd


def _wheel(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    return buf.getvalue()


def _opener(meta: dict, blob: bytes):
    def open_url(url: str):
        if url.endswith("/json"):
            return io.BytesIO(json.dumps(meta).encode())
        return io.BytesIO(blob)
    return open_url


def _meta(blob: bytes, filename: str, sha: str | None = None) -> dict:
    other = {"packagetype": "bdist_wheel", "filename": "x-1-py3-none-manylinux_2_17_x86_64.whl",
             "url": "https://files/linux", "size": 1, "digests": {"sha256": "0"}}
    win = {"packagetype": "bdist_wheel", "filename": filename, "url": "https://files/win",
           "size": len(blob), "digests": {"sha256": sha or hashlib.sha256(blob).hexdigest()}}
    return {"urls": [other, win]}


@pytest.fixture
def pkgdir(tmp_path, monkeypatch):
    monkeypatch.setattr(bd, "AI_PACKAGES_DIR", tmp_path / "packages")
    monkeypatch.setattr(bd, "_wheel_platform", lambda: "win_amd64")
    yield tmp_path / "packages"
    for entry in list(sys.path):
        if entry.startswith(str(tmp_path)):
            sys.path.remove(entry)


def test_fetches_the_windows_wheel_and_unpacks_it(pkgdir):
    blob = _wheel({"fakevoice/__init__.py": "X = 1\n"})
    ok = bd.fetch_wheel("fakevoice", "1.0", log=lambda m: None,
                        opener=_opener(_meta(blob, "fakevoice-1.0-py3-none-win_amd64.whl"), blob))
    assert ok
    assert (pkgdir / "fakevoice" / "__init__.py").is_file()
    assert not list(pkgdir.glob("*.part"))
    assert str(pkgdir.resolve()) in sys.path


def test_rejects_a_download_with_the_wrong_checksum(pkgdir):
    blob = _wheel({"fakevoice/__init__.py": ""})
    logs = []
    ok = bd.fetch_wheel("fakevoice", "1.0", log=logs.append,
                        opener=_opener(_meta(blob, "fakevoice-1.0-py3-none-win_amd64.whl", sha="bad"), blob))
    assert not ok and "checksum" in logs[-1]
    assert not (pkgdir / "fakevoice").exists()


def test_rejects_a_wheel_that_writes_outside_its_folder(pkgdir):
    blob = _wheel({"../escape.py": "boom"})
    ok = bd.fetch_wheel("fakevoice", "1.0", log=lambda m: None,
                        opener=_opener(_meta(blob, "fakevoice-1.0-py3-none-win_amd64.whl"), blob))
    assert not ok
    assert not (pkgdir.parent / "escape.py").exists()


def test_pure_python_wheel_is_used_when_no_windows_build_exists():
    files = [{"packagetype": "sdist", "filename": "a-1.tar.gz"},
             {"packagetype": "bdist_wheel", "filename": "a-1-py3-none-any.whl"}]
    assert bd._pick_wheel(files, "win_amd64")["filename"] == "a-1-py3-none-any.whl"


def test_voice_packages_count_as_missing_for_setup(monkeypatch):
    monkeypatch.delenv("NIKKI_TTS_BACKEND", raising=False)
    assert {"phonemizer", "espeakng_loader"} <= set(bd._key_imports())
    assert set(bd.WHEELS) == {"phonemizer", "espeakng-loader"}
