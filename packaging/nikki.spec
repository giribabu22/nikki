# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for building standalone Windows Nikki bundle (Phase 3)."""

from pathlib import Path

ROOT = Path(SPECPATH).parent

datas = [
    (str(ROOT / "nikki" / "assets"), "nikki/assets"),
    (str(ROOT / ".env.example"), "."),
    (str(ROOT / "THIRD_PARTY_NOTICES.md"), "."),
    (str(ROOT / "LICENSE"), "."),
]

hiddenimports = [
    "PySide6.QtQuick3D",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuick",
    "PySide6.QtQml",
    "faster_whisper",
    "mediapipe",
    "cv2",
    "playwright",
    "psutil",
    "pycaw",
]

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Nikki",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="Nikki",
)
