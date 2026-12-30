import re
import sys
from pathlib import Path

import pytest

from scripts import build_package

ROOT = Path(__file__).resolve().parent.parent


def test_deb_names_the_libraries_the_app_needs_to_open(tmp_path, monkeypatch):
    monkeypatch.setattr(build_package.sys, "platform", "linux")
    monkeypatch.setattr(build_package.shutil, "which", lambda name: name)
    monkeypatch.setattr(build_package.subprocess, "call", lambda *a, **k: 0)
    core = tmp_path / "nikki" / "core"
    core.mkdir(parents=True)
    (core / "version.py").write_text('APP_VERSION = "9.9.9"\n', encoding="utf-8")
    app = tmp_path / "dist" / "Nikki_App"
    app.mkdir(parents=True)
    (app / "Nikki").write_bytes(b"x")

    assert build_package.build_deb(tmp_path) == 0

    control = next((tmp_path / "dist").glob("nikki_*/DEBIAN/control")).read_text(encoding="utf-8")
    depends = re.search(r"^Depends: (.+)$", control, re.MULTILINE).group(1).split(", ")
    assert {"libegl1", "libgl1", "libasound2-data", "libpulse0"} <= set(depends)


@pytest.mark.parametrize("spec", ["nikki.spec", "nikki_slim.spec"])
def test_mac_and_linux_builds_bundle_the_keychain_library(spec):
    text = (ROOT / "packaging" / spec).read_text(encoding="utf-8")
    assert 'collect_submodules("keyring.backends")' in text
    assert 'copy_metadata("keyring")' in text
    assert re.search(r'^keyring==.*sys_platform != "win32"', (ROOT / "requirements.txt").read_text(encoding="utf-8"), re.MULTILINE)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows stores keys with DPAPI")
def test_keyring_is_installed_on_mac_and_linux():
    import keyring

    assert callable(keyring.set_password)
