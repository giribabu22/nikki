# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for building standalone Windows Nikki bundle (Phase 3)."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

ROOT = Path(SPECPATH).parent

datas = [
    (str(ROOT / "nikki" / "assets"), "nikki/assets"),
    (str(ROOT / "scripts" / "bootstrap_dependencies.py"), "scripts"),
    (str(ROOT / ".env.example"), "."),
    (str(ROOT / "THIRD_PARTY_NOTICES.md"), "."),
    (str(ROOT / "LICENSE"), "."),
] + collect_data_files("mediapipe") + collect_data_files("faster_whisper") + collect_data_files("speech_recognition") + collect_data_files("ctranslate2") + collect_data_files("omnivoice")

binaries = collect_dynamic_libs("ctranslate2")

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
    "mcp",
    "mcp.client.stdio",
    "anyio",
    "win32gui",
    "win32process",
    "win32con",
]

excludes = [
    "jax",
    "jaxlib",
    "gradio",
    "pytest",
]

# The light build (2026-11-26): her default voice is Kokoro on onnxruntime and
# Whisper runs on the CPU, so torch and everything that only OmniVoice or the
# embedding model needs stays out -- ~3.8 GB of the old 5 GB bundle.
# OmniVoice (NIKKI_TTS_BACKEND=omnivoice) needs a source install with the
# hq-voice extra. These win over the hiddenimports above.
excludes += [
    "torch",
    "torchaudio",
    "omnivoice",
    "transformers",
    "sympy",
    "numba",
    "llvmlite",
    "librosa",
    "sklearn",
    "pandas",
    "scipy",  # only jax/librosa/scikit-learn wanted it; Nikki never imports it
    # Kokoro's phoneme front end is GPL-3.0; it isn't bundled until that's
    # decided (THIRD_PARTY_NOTICES.md). Without it the frozen app speaks
    # with Windows' built-in voice, or the bootstrapper fetches it at first run.
    "phonemizer",
    "espeakng_loader",
    # Qt modules Nikki never imports (QtWebEngineCore alone is ~150 MB).
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtGraphs",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DAnimation",
]
hiddenimports += ["onnxruntime"]

# Qt files PyInstaller's hooks collect anyway (the QML plugin sweep pulls in
# the WebEngine, old Qt3D, Charts, ... plugins and their DLLs). None of these
# is linked by the modules Nikki uses (Widgets, Quick, QuickWidgets, Quick3D).
UNUSED_QT_PATTERNS = [
    "qt6webengine",
    "qtwebengineprocess",
    "qml/qtwebengine",
    "qt6webchannel",
    "qml/qtwebchannel",
    "qt6pdf",
    "qml/qtpdf",
    "qt6charts",
    "qml/qtcharts",
    "qt6datavisualization",
    "qml/qtdatavisualization",
    "qt6graphs",
    "qml/qtgraphs",
    "qt63d",
    "qml/qt3d",
    "qtwebengine_locales",
    "qtwebengine_devtools",
]

# Strip only unlinked precompiled caches that are safe to remove without breaking DLL import tables
UNWANTED_CUDA_PATTERNS = [
    "cudnn_engines_precompiled",
]

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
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
    name="Nikki_App",
)
