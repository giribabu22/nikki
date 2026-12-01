# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for a LIGHTWEIGHT Nikki bundle (~250 MB installer).

Heavy AI/ML packages (torch, ctranslate2, transformers, llvmlite, omnivoice
weights) are NOT bundled here. They are downloaded by the in-app bootstrapper
(scripts/bootstrap_dependencies.py) on first launch via pip + HuggingFace Hub.

This produces a ~250 MB installer that installs in seconds and downloads
AI components in the background on first run.
"""

from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files

ROOT = Path(SPECPATH).parent

datas = [
    (str(ROOT / "nikki" / "assets"), "nikki/assets"),
    (str(ROOT / ".env.example"), "."),
    (str(ROOT / "THIRD_PARTY_NOTICES.md"), "."),
    (str(ROOT / "LICENSE"), "."),
    (str(ROOT / "scripts" / "bootstrap_dependencies.py"), "scripts"),
] + collect_data_files("mediapipe") + collect_data_files("speech_recognition") + collect_data_files("faster_whisper")

hiddenimports = [
    "pyaudio",
    # UI framework
    "PySide6.QtQuick3D",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuick",
    "PySide6.QtQml",
    "PySide6.QtSvg",
    # Vision / camera (bundled - needed at first launch)
    "mediapipe",
    "cv2",
    # Audio playback
    "sounddevice",
    # Network / scraping
    "playwright",
    "requests",
    "beautifulsoup4",
    "lxml",
    # Utilities
    "psutil",
    "pycaw",
    "comtypes",
    "comtypes.client",
    "uiautomation",
    "pyperclip",
    "deep_translator",
    "pydantic",
    "pyautogui",
    "speech_recognition",
    "huggingface_hub",
    "mcp",
    "mcp.client.stdio",
    "anyio",
    "win32gui",
    "win32process",
    "win32con",
]

# Exclude ALL heavy ML/AI packages - they will be pip-installed post-setup
excludes = [
    # GPU / AI - downloaded by bootstrapper
    "torch",
    "torchaudio",
    "torchvision",
    "transformers",
    "ctranslate2",
    "faster_whisper",
    "omnivoice",
    "llvmlite",
    "numba",
    # Build / test tools never needed at runtime
    "jax",
    "jaxlib",
    "gradio",
    "pytest",
    "matplotlib",
    # Pandas / sklearn / scipy only used by optional analytics
    "pandas",
    "sklearn",
    "scikit_learn",
    # Qt modules Nikki never imports (QtWebEngineCore alone is ~150 MB)
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtPdf",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtGraphs",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
]

# Qt files PyInstaller's QML plugin sweep collects anyway; none is linked by
# the modules Nikki uses (Widgets, Quick, QuickWidgets, Quick3D).
UNUSED_QT_PATTERNS = [
    "qt6webengine", "qtwebengineprocess", "qml/qtwebengine", "qtwebengine_locales", "qtwebengine_devtools",
    "qt6webchannel", "qml/qtwebchannel", "qt6pdf", "qml/qtpdf", "qt6charts", "qml/qtcharts",
    "qt6datavisualization", "qml/qtdatavisualization", "qt6graphs", "qml/qtgraphs", "qt63d", "qml/qt3d",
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


def _used_qt(item) -> bool:
    dest = item[0].lower().replace("\\", "/")
    return not any(pat in dest for pat in UNUSED_QT_PATTERNS)


a.binaries = [item for item in a.binaries if _used_qt(item)]
a.datas = [item for item in a.datas if _used_qt(item)]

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
    name="Nikki_Slim",
)
