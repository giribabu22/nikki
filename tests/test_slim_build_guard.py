from pathlib import Path

from scripts.build_package import audit_slim_bundle, audit_slim_setup, validate_packaging_files


def _bundle(tmp_path: Path) -> Path:
    dist = tmp_path / "Nikki_Slim"
    (dist / "_internal" / "PySide6").mkdir(parents=True)
    (dist / "Nikki.exe").write_bytes(b"x" * 1024)
    (dist / "_internal" / "nikki-ctl.exe").write_bytes(b"x")
    return dist


def test_clean_slim_bundle_passes(tmp_path):
    assert audit_slim_bundle(_bundle(tmp_path)) == []


def test_slim_bundle_without_the_rust_engine_fails(tmp_path):
    dist = _bundle(tmp_path)
    (dist / "_internal" / "nikki-ctl.exe").unlink()
    assert any("nikki-ctl" in e for e in audit_slim_bundle(dist))


def test_heavy_package_in_slim_bundle_fails(tmp_path):
    dist = _bundle(tmp_path)
    (dist / "_internal" / "cv2").mkdir()
    (dist / "_internal" / "playwright").mkdir()
    errors = audit_slim_bundle(dist)
    assert any("cv2" in e for e in errors)
    assert any("playwright" in e for e in errors)


def test_slim_bundle_over_budget_fails(tmp_path, monkeypatch):
    dist = _bundle(tmp_path)
    (dist / "_internal" / "big.bin").write_bytes(b"x" * (2 * 1024 * 1024))
    monkeypatch.setenv("NIKKI_SLIM_BUNDLE_BUDGET_MB", "1")
    assert any("over the 1 MB budget" in e for e in audit_slim_bundle(dist))


def test_slim_setup_over_budget_fails(tmp_path, monkeypatch):
    setup = tmp_path / "Nikki_Slim_Setup.exe"
    setup.write_bytes(b"x" * (2 * 1024 * 1024))
    monkeypatch.setenv("NIKKI_SLIM_SETUP_BUDGET_MB", "1")
    assert audit_slim_setup(setup)
    monkeypatch.setenv("NIKKI_SLIM_SETUP_BUDGET_MB", "5")
    assert audit_slim_setup(setup) == []


def test_slim_spec_must_exclude_heavy_packages(tmp_path):
    root = Path(__file__).resolve().parent.parent
    assert validate_packaging_files(root) == []
    fake = tmp_path / "root"
    (fake / "packaging").mkdir(parents=True)
    for name in ("nikki.spec", "Package.appxmanifest", "nikki.entitlements"):
        (fake / "packaging" / name).write_bytes((root / "packaging" / name).read_bytes())
    slim = (root / "packaging" / "nikki_slim.spec").read_text(encoding="utf-8")
    (fake / "packaging" / "nikki_slim.spec").write_text(slim.replace('    "mediapipe",\n', "", 1), encoding="utf-8")
    errors = validate_packaging_files(fake)
    assert any("heavy package mediapipe" in e for e in errors)
