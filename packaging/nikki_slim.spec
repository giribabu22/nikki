# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the slim Nikki bundle (installer well under 1 GB).

Bundled: the app, Qt, speech recognition (faster-whisper on CTranslate2) and
onnxruntime. Not bundled, fetched after install with no Python needed: the GPL
voice front end (espeak-ng and its Python wrapper) and the voice, speech and
memory model files by the in-app setup, and the camera (OpenCV) and gestures
(MediaPipe) add-ons the first time they are used
(nikki/core/packs.py). PyAV is left out: Nikki gives faster-whisper raw
samples, never files to decode (interaction/stt.py stubs the import)."""

import os
import platform
import re
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parent

def _safe_collect_data(pkg: str):
    try:
        return collect_data_files(pkg)
    except Exception:
        return []


datas = [
    (str(ROOT / "nikki" / "assets"), "nikki/assets"),
    (str(ROOT / ".env.example"), "."),
    (str(ROOT / "THIRD_PARTY_NOTICES.md"), "."),
    (str(ROOT / "LICENSE"), "."),
    (str(ROOT / "scripts" / "bootstrap_dependencies.py"), "scripts"),
]
for _pkg in ("speech_recognition", "mcp", "faster_whisper"):
    datas += _safe_collect_data(_pkg)

binaries = []

hiddenimports = [
    "pyaudio",
    "PySide6.QtQuick3D",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuick",
    "PySide6.QtQml",
    "PySide6.QtSvg",
    "sounddevice",
    "requests",
    "bs4",
    "lxml",
    "psutil",
    "pyperclip",
    "deep_translator",
    "pydantic",
    "pyautogui",
    "speech_recognition",
    "huggingface_hub",
    "faster_whisper",
    "ctranslate2",
    "onnxruntime",
    "tokenizers",
    "joblib",
    "attrs",
    "dlinfo",
    "mcp",
    "mcp.client.stdio",
    "nikki.agent.control",
    "nikki.agent.skills.research",
    "nikki.ui.ui_agent_approval",
    "nikki.ui.ui_agent_tasks",
    "nikki.ui.ui_task_chip",
    "mcp.server.mcpserver",
    "anyio",
    "anyio._backends._asyncio",
    "nikki.ai.local_llm_server",
    "nikki.core.mcp.servers.dev_tools_server",
    "nikki.core.mcp.servers.browser_mcp_server",
]

if sys.platform != "win32":
    hiddenimports += collect_submodules("keyring.backends")
    datas += copy_metadata("keyring")

if sys.platform == "win32":
    hiddenimports += [
        "pycaw",
        "comtypes",
        "comtypes.client",
        "uiautomation",
        "win32gui",
        "win32process",
        "win32con",
        "nikki.core.mcp.servers.windows_automation_server",
        "nikki.agent.drivers.rust_ctl",
    ]
    _nikki_ctl_exe = ROOT / "native" / "target" / "release" / "nikki-ctl.exe"
    if not _nikki_ctl_exe.is_file():
        raise SystemExit(f"{_nikki_ctl_exe} is missing: run 'cargo build --release -p nikki-ctl' in the native folder")
    binaries.append((str(_nikki_ctl_exe), "."))

excludes = [
    "litert_lm",
    "cv2",
    "mediapipe",
    "playwright",
    "greenlet",
    "pyee",
    "av",
    "hf_xet",
    "tkinter",
    "_tkinter",
    "phonemizer",
    "espeakng_loader",
    "torch",
    "torchaudio",
    "torchvision",
    "transformers",
    "omnivoice",
    "llvmlite",
    "numba",
    "jax",
    "jaxlib",
    "gradio",
    "pytest",
    "matplotlib",
    "pandas",
    "sklearn",
    "scikit_learn",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtPdf",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtGraphs",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.QtLocation",
    "PySide6.QtPositioning",
    "PySide6.QtPositioningQuick",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtSpatialAudio",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtStateMachine",
    "PySide6.QtVirtualKeyboard",
    "PySide6.QtTest",
    "PySide6.QtSql",
    "PySide6.QtWebSockets",
    "PySide6.QtSensors",
    "PySide6.QtTextToSpeech",
    "PySide6.QtWebView",
    "PySide6.QtQuickControls2",
    "PySide6.QtQuickDialogs2",
    "PySide6.QtQuickTemplates2",
    "PySide6.QtQuickParticles",
    "PySide6.QtQuick3DXr",
    "PySide6.QtQuick3DParticles",
]

_ULTRA_SLIM = os.environ.get("NIKKI_ULTRA_SLIM", "").strip().lower() in ("1", "true", "yes")

UNUSED_QT_PATTERNS = [
    "qt6webengine", "qtwebengine", "qtwebengineprocess", "qml/qtwebengine", "qtwebengine_locales", "qtwebengine_devtools",
    "qt6webchannel", "qtwebchannel", "qml/qtwebchannel",
    "qt6pdf", "qtpdf", "qml/qtpdf",
    "qt6charts", "qtcharts", "qml/qtcharts",
    "qt6datavisualization", "qtdatavisualization", "qml/qtdatavisualization",
    "qt6graphs", "qtgraphs", "qml/qtgraphs",
    "qt63d", "qt3d", "qml/qt3d",
    # Unused Qt6 runtime modules (Nikki only uses QtQuick, QtQuick3D, QtQuick.Timeline, QtWidgets, QtSvg)
    "qt6location", "qml/qtlocation",
    "qt6positioning", "qml/qtpositioning",
    "qt6multimedia", "qml/qtmultimedia",
    "qt6spatialaudio",
    "qt6remoteobjects", "qml/qtremoteobjects",
    "qt6scxml", "qml/qtscxml",
    "qt6statemachine",
    "qt6virtualkeyboard", "qml/qtquick/virtualkeyboard",
    "qt6test", "qml/qttest",
    "qt6sql",
    "qt6websockets", "qml/qtwebsockets",
    "qt6sensors", "qml/qtsensors",
    "qt6texttospeech", "qml/qttexttospeech",
    "qt6webview", "qml/qtwebview",
    "qml/qt5compat",
    "qt6quickcontrols2", "qml/qtquick/controls", "qml/qtquick/nativestyle",
    "qt6quickdialogs2", "qml/qtquick/dialogs",
    "qt6quicktemplates2", "qml/qtquick/templates",
    "qt6quickparticles", "qml/qtquick/particles",
    "qt6quick3dxr", "qt6quick3dparticles",
    "qml/qtquick/localstorage",
    "qml/qtquick/pdf",
]

if _ULTRA_SLIM:
    # Saves ~19.7 MB on Windows; requires hardware OpenGL drivers on the target machine.
    UNUSED_QT_PATTERNS.append("opengl32sw.dll")

UNWANTED_ASSET_PATTERNS = [
    "speech_recognition/pocketsphinx-data",
    "pyside6/translations/",
    "_tcl_data",
    "_tk_data",
    "tcl86t.dll",
    "tk86t.dll",
    "nikki/assets/art/",
    "nikki/assets/logo/nikki-logo-master.png",
    "nikki/assets/3d/clonex",
    "nikki/assets/3d/mira",
    "nikki/assets/3d/michelle",
    "nikki/assets/3d/xbot",
    "nikki/assets/3d/meshes",
    "nikki/assets/3d/kakeruze.glb",
    "nikki/assets/3d/avatar3dscene.qml",
    "nikki/assets/3d/nikki_model.qml",
    "nikki/assets/sprites/nikki-model.glb",
]

if sys.platform == "win32":
    UNWANTED_ASSET_PATTERNS += ["speech_recognition/flac-linux", "speech_recognition/flac-mac", "nikki/assets/nikki.icns"]
elif sys.platform == "darwin":
    UNWANTED_ASSET_PATTERNS += ["nikki/assets/nikki.ico"]
else:
    UNWANTED_ASSET_PATTERNS += ["nikki/assets/nikki.icns", "nikki/assets/nikki.ico"]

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


def _allowed_entry(item) -> bool:
    dest = item[0].lower().replace("\\", "/")
    return not any(pat in dest for pat in (*UNUSED_QT_PATTERNS, *UNWANTED_ASSET_PATTERNS))


if sys.platform == "darwin" and platform.machine() == "arm64":
    UNWANTED_ASSET_PATTERNS += ["speech_recognition/flac-"]

a.binaries = [item for item in a.binaries if _allowed_entry(item)]

if sys.platform == "win32":
    _PY_DLLS = Path(sys.base_prefix) / "DLLs"
    _OPENSSL = ("libssl-3-x64.dll", "libcrypto-3-x64.dll", "libssl-3.dll", "libcrypto-3.dll")

    def _python_openssl(item):
        dest, src, kind = item
        own = _PY_DLLS / Path(dest).name
        if Path(dest).name.lower() in _OPENSSL and own.is_file():
            return (dest, str(own), kind)
        return item

    a.binaries = [_python_openssl(item) for item in a.binaries]

if sys.platform.startswith("linux"):
    a.binaries = [item for item in a.binaries if not Path(item[0]).name.startswith("libmvec.so")]

a.datas = [item for item in a.datas if _allowed_entry(item)]

pyz = PYZ(a.pure)

if sys.platform == "win32":
    _icon_path = ROOT / "nikki" / "assets" / "nikki.ico"
elif sys.platform == "darwin":
    _icon_path = ROOT / "nikki" / "assets" / "nikki.icns"
else:
    _icon_path = ROOT / "nikki" / "assets" / "nikki.png"

_exe_icon = str(_icon_path) if _icon_path.is_file() else None
_app_version = re.search(
    r'APP_VERSION = "([^"]+)"', (ROOT / "nikki" / "core" / "version.py").read_text(encoding="utf-8")
).group(1)
_sign_identity = os.environ.get("NIKKI_CODESIGN_IDENTITY") or None
_entitlements = str(ROOT / "packaging" / "nikki.entitlements") if _sign_identity else None

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Nikki",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=_exe_icon,
    codesign_identity=_sign_identity,
    entitlements_file=_entitlements,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Nikki_Slim",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="Nikki.app",
        icon=_exe_icon,
        bundle_identifier="com.nikki.companion",
        version=_app_version,
        info_plist={
            "CFBundleDisplayName": "Nikki",
            "CFBundleShortVersionString": _app_version,
            "CFBundleVersion": _app_version,
            "LSMinimumSystemVersion": "14.0",
            "LSUIElement": True,
            "NSHighResolutionCapable": True,
            "NSMicrophoneUsageDescription": "Nikki uses your microphone for voice commands and conversation.",
            "NSCameraUsageDescription": "Nikki uses your camera for optional face-gate and hand-gesture controls.",
        },
    )
