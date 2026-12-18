from __future__ import annotations

import hashlib
import io
import json
import sys
import zipfile

import pytest

from nikki.core import packs


def _wheel_bytes(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return buf.getvalue()


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _opener(name: str, version: str, payload: bytes, digest: str | None = None):
    filename = f"{name.replace('-', '_')}-{version}-py3-none-any.whl"
    meta = {"urls": [{"packagetype": "bdist_wheel", "filename": filename, "size": len(payload),
                      "url": f"https://files/{filename}",
                      "digests": {"sha256": digest or hashlib.sha256(payload).hexdigest()}}]}

    def open_url(url):
        if url.endswith("/json"):
            return _Resp(json.dumps(meta).encode())
        return _Resp(payload)

    return open_url


@pytest.fixture
def fake_pack(monkeypatch, tmp_path):
    monkeypatch.setattr(packs, "packages_dir", lambda: tmp_path / "packages")
    pack = packs.Pack("demo", "Demo add-on", "testing", ("nikki_demo_pack_mod",),
                      (("nikki-demo-pack", "1.0"),), 1)
    monkeypatch.setitem(packs.PACKS, "demo", pack)
    yield tmp_path
    sys.path[:] = [p for p in sys.path if str(tmp_path) not in p]
    sys.modules.pop("nikki_demo_pack_mod", None)


def test_install_downloads_checks_and_makes_the_module_importable(fake_pack):
    payload = _wheel_bytes({"nikki_demo_pack_mod/__init__.py": "VALUE = 7\n"})
    assert packs.missing("demo") == ["demo"]
    ok, msg = packs.install("demo", opener=_opener("nikki-demo-pack", "1.0", payload))
    assert ok, msg
    assert packs.installed("demo")
    import nikki_demo_pack_mod

    assert nikki_demo_pack_mod.VALUE == 7


def test_a_bad_checksum_installs_nothing(fake_pack):
    payload = _wheel_bytes({"nikki_demo_pack_mod/__init__.py": "VALUE = 7\n"})
    ok, msg = packs.install("demo", opener=_opener("nikki-demo-pack", "1.0", payload, digest="0" * 64))
    assert not ok and "checksum" in msg
    assert not (fake_pack / "packages" / "nikki_demo_pack_mod").exists()
    assert not list((fake_pack / "packages").glob("*.part"))


def test_a_path_escape_is_refused(fake_pack):
    payload = _wheel_bytes({"../evil.py": "x = 1\n"})
    ok, msg = packs.install("demo", opener=_opener("nikki-demo-pack", "1.0", payload))
    assert not ok and "unsafe" in msg
    assert not (fake_pack / "evil.py").exists()


def test_gestures_needs_the_camera_pack_first(monkeypatch):
    present = {"cv2": False, "mediapipe": False}
    monkeypatch.setattr(packs, "_present", lambda module: present.get(module, True))
    assert packs.missing("gestures") == ["camera", "gestures"]
    assert packs.download_mb("gestures") == packs.PACKS["camera"].size_mb + packs.PACKS["gestures"].size_mb
    present["cv2"] = True
    assert packs.missing("gestures") == ["gestures"]


def test_ensure_raises_a_readable_error_when_the_download_fails(monkeypatch):
    monkeypatch.setattr(packs, "installed", lambda name: False)
    monkeypatch.setattr(packs, "download_mb", lambda name: 43)
    monkeypatch.setattr(packs, "install", lambda name: (False, "Browser control couldn't be downloaded: offline"))
    notes = []
    with pytest.raises(RuntimeError, match="offline"):
        packs.ensure("browser", lambda title, text: notes.append(title))
    assert notes == ["Getting Browser control", "Browser control"]


def test_ui_offer_runs_now_when_installed_and_asks_otherwise(monkeypatch):
    from nikki.ui import ui_packs

    ran = []
    monkeypatch.setattr(packs, "installed", lambda name: True)
    assert ui_packs.offer(None, "camera", lambda: ran.append(1), ask_fn=lambda *a: pytest.fail("asked"))
    assert ran == [1]
    monkeypatch.setattr(packs, "installed", lambda name: False)
    downloads = []
    monkeypatch.setattr(ui_packs, "download", lambda name, then=None: downloads.append(name))
    assert ui_packs.offer(None, "camera", lambda: ran.append(2), ask_fn=lambda *a: False) is False
    assert downloads == [] and ran == [1]
    ui_packs.offer(None, "camera", lambda: ran.append(2), ask_fn=lambda *a: True)
    assert downloads == ["camera"]
