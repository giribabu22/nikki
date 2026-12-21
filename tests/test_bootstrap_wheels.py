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
    monkeypatch.setattr(bd, "_supported_tags", lambda: ["py3-none-win_amd64", "py3-none-any"])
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
    assert bd._pick_wheel(files, ["py3-none-win_amd64", "py3-none-any"])["filename"] == "a-1-py3-none-any.whl"


def test_voice_packages_count_as_missing_for_setup(monkeypatch):
    monkeypatch.delenv("NIKKI_TTS_BACKEND", raising=False)
    assert {"phonemizer", "espeakng_loader"} <= set(bd._key_imports())
    assert set(bd.WHEELS) == {"phonemizer", "espeakng-loader"}


ESPEAK_FILES = [
    {"packagetype": "bdist_wheel", "filename": f"espeakng_loader-0.2.4-py3-none-{plat}.whl"}
    for plat in (
        "macosx_10_12_x86_64",
        "macosx_11_0_arm64",
        "manylinux_2_17_x86_64.manylinux2014_x86_64",
        "manylinux_2_28_aarch64",
        "win_amd64",
        "win_arm64",
    )
]


def _linux(arch: str, glibc_minor: int) -> list[str]:
    plats = [f"manylinux_2_{m}_{arch}" for m in range(glibc_minor, 16, -1)]
    plats += [f"manylinux2014_{arch}", f"linux_{arch}"]
    return [f"py3-none-{p}" for p in plats] + ["py3-none-any"]


def _mac(arch: str, major: int) -> list[str]:
    from packaging.tags import mac_platforms

    return [f"py3-none-{p}" for p in mac_platforms((major, 0), arch)] + ["py3-none-any"]


@pytest.mark.parametrize(
    "supported, expected",
    [
        (["py3-none-win_amd64", "py3-none-any"], "win_amd64"),
        (["py3-none-win_arm64", "py3-none-any"], "win_arm64"),
        (_linux("x86_64", 35), "manylinux_2_17_x86_64.manylinux2014_x86_64"),
        (_linux("aarch64", 31), "manylinux_2_28_aarch64"),
        (_mac("arm64", 14), "macosx_11_0_arm64"),
        (_mac("x86_64", 13), "macosx_10_12_x86_64"),
    ],
)
def test_each_computer_gets_its_own_espeak_build(supported, expected):
    assert bd._pick_wheel(ESPEAK_FILES, supported)["filename"].endswith(f"-{expected}.whl")


def test_a_linux_too_old_for_any_build_gets_nothing():
    assert bd._pick_wheel(ESPEAK_FILES, _linux("aarch64", 27)) is None


def test_this_computer_reports_its_own_tags():
    tags = bd._supported_tags()
    assert tags[-1].endswith("-none-any")
    if sys.platform == "win32":
        assert any(t.endswith("-win_amd64") or t.endswith("-win_arm64") for t in tags)


def _fake_espeak(monkeypatch, library_exists: bool, tmp_path):
    import types

    lib = tmp_path / "libespeak-ng.so"
    if library_exists:
        lib.write_bytes(b"")
    monkeypatch.setitem(sys.modules, "espeakng_loader", types.SimpleNamespace(get_library_path=lambda: str(lib)))


@pytest.mark.parametrize("exists", [True, False])
def test_voice_library_ok_needs_the_library_file(monkeypatch, tmp_path, exists):
    _fake_espeak(monkeypatch, exists, tmp_path)
    assert bd.voice_library_ok() is exists


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(bd, "STATE_FILE", tmp_path / "bootstrap_done.json")
    monkeypatch.setattr(bd, "LOG_FILE", tmp_path / "bootstrap.log")
    monkeypatch.setattr(bd, "AI_PACKAGES_DIR", tmp_path / "packages")
    monkeypatch.delenv("NIKKI_TTS_BACKEND", raising=False)
    monkeypatch.setattr(bd, "_key_imports", lambda: ["json"])
    return tmp_path


def test_setup_is_needed_while_the_voice_library_is_for_another_system(state, monkeypatch):
    monkeypatch.setattr(bd, "voice_library_ok", lambda: False)
    assert bd.needs_bootstrap()
    monkeypatch.setattr(bd, "voice_library_ok", lambda: True)
    assert not bd.needs_bootstrap()
    assert bd._load_state()["done"]


def test_a_done_setup_with_the_wrong_voice_library_fetches_it_again(state, monkeypatch):
    bd._save_state(True, "earlier run")
    checks = iter([False, True])
    monkeypatch.setattr(bd, "voice_library_ok", lambda: next(checks))
    monkeypatch.setattr(bd, "_has_package", lambda name: True)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    fetched = []
    monkeypatch.setattr(bd, "fetch_wheel", lambda name, version, log=None: fetched.append(name) or True)
    monkeypatch.setattr(bd, "_pip", lambda *a, **k: pytest.fail("pip must not run in a frozen build"))
    assert bd.bootstrap(progress_cb=lambda *a: None)
    assert fetched == ["espeakng-loader"]
    assert bd._load_state()["done"]


def test_setup_fails_when_the_voice_library_still_does_not_fit(state, monkeypatch):
    monkeypatch.setattr(bd, "voice_library_ok", lambda: False)
    monkeypatch.setattr(bd, "_has_package", lambda name: True)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(bd, "fetch_wheel", lambda name, version, log=None: True)
    assert not bd.bootstrap(progress_cb=lambda *a: None)
    assert not bd._load_state()["done"]


def test_skipping_is_remembered(state):
    assert not bd.skipped()
    bd.mark_skipped()
    assert bd.skipped()


def _frozen_bundle(tmp_path, monkeypatch, needs: bool, skipped: bool):
    scripts = tmp_path / "bundle" / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "bootstrap_dependencies.py").write_text(
        f"def needs_bootstrap():\n    return {needs}\n\ndef skipped():\n    return {skipped}\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "bundle"), raising=False)
    from nikki.ui import ui_model_downloader

    shown = []
    monkeypatch.setattr(ui_model_downloader, "_run_bootstrap_downloader", lambda module: shown.append(module))
    return shown


@pytest.mark.parametrize(
    "needs, skipped, expect_dialog",
    [(True, False, True), (True, True, False), (False, False, False)],
)
def test_a_frozen_build_offers_the_voice_download_on_first_run(tmp_path, monkeypatch, needs, skipped, expect_dialog):
    from nikki import main as nikki_main

    shown = _frozen_bundle(tmp_path, monkeypatch, needs, skipped)
    nikki_main._run_bootstrapper_if_needed()
    assert bool(shown) is expect_dialog


class _VoiceOnlyModule:
    def __init__(self, ok: bool):
        self.ok = ok
        self.ran = 0

    def light_install(self):
        return True

    def bootstrap(self, progress_cb=None):
        self.ran += 1
        progress_cb(100, "done")
        return self.ok


@pytest.mark.parametrize("ok", [True, False])
def test_the_voice_only_dialog_downloads_by_itself(ok):
    import time

    from PySide6.QtWidgets import QApplication, QDialog

    from nikki.ui.ui_model_downloader import _BootstrapDialog

    app = QApplication.instance() or QApplication([])
    module = _VoiceOnlyModule(ok)
    dlg = _BootstrapDialog(module)
    assert "10 MB" in dlg._dl_btn.text()
    assert dlg._skip_btn.text() == "Skip (No Voice)"
    dlg.show()
    dlg._start()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and dlg.result() != QDialog.DialogCode.Accepted:
        app.processEvents()
        time.sleep(0.02)
    assert module.ran == 1
    assert (dlg.result() == QDialog.DialogCode.Accepted) is ok
    if not ok:
        assert "Try again" in dlg._dl_btn.text()
        assert "internet" in dlg._status_lbl.text()
    dlg.close()
