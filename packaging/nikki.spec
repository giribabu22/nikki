# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for building standalone Windows Nikki bundle (Phase 3)."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files

ROOT = Path(SPECPATH).parent

datas = [
    (str(ROOT / "nikki" / "assets"), "nikki/assets"),
    (str(ROOT / "scripts" / "bootstrap_dependencies.py"), "scripts"),
    (str(ROOT / ".env.example"), "."),
    (str(ROOT / "THIRD_PARTY_NOTICES.md"), "."),
    (str(ROOT / "LICENSE"), "."),
] + collect_data_files("mediapipe")

hiddenimports = [
    "pyaudio",
    "PySide6.QtQuick3D",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuick",
    "PySide6.QtQml",
    "PySide6.QtSvg",
    "faster_whisper",
    "ctranslate2",
    "mediapipe",
    "cv2",
    "sounddevice",
    "scipy",
    "scipy.signal",
    "scipy.io.wavfile",
    "playwright",
    "psutil",
    "pycaw",
    "comtypes",
    "comtypes.client",
    "uiautomation",
    "pyperclip",
    "requests",
    "beautifulsoup4",
    "lxml",
    "deep_translator",
    "huggingface_hub",
    "pydantic",
    "speech_recognition",
    "pyautogui",
    "transformers",
    "torch",
    "omnivoice",
]

excludes = [
    "jax",
    "jaxlib",
    "gradio",
    "pytest",
]

# Strip only unlinked precompiled caches that are safe to remove without breaking DLL import tables
UNWANTED_CUDA_PATTERNS = [
    "cudnn_engines_precompiled",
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
    excludes=excludes,
    noarchive=False,
)

# Strip out heavy redundant CUDA DLLs that Nikki voice & UI models never touch
a.binaries = [
    item for item in a.binaries
    if not any(pat in item[0].lower() for pat in UNWANTED_CUDA_PATTERNS)
]
a.datas = [
    item for item in a.datas
    if not any(pat in item[0].lower() for pat in UNWANTED_CUDA_PATTERNS)
]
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
    icon=str(ROOT / "nikki" / "assets" / "nikki.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="Nikki_App",
)
