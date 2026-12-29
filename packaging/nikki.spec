# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for building standalone Nikki bundle (Windows, Linux/Ubuntu, macOS)."""

import os
import platform
import re
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parent


def _safe_collect_data(pkg: str):
    try:
        return collect_data_files(pkg)
    except Exception:
        return []


def _safe_collect_libs(pkg: str):
    try:
        return collect_dynamic_libs(pkg)
    except Exception:
        return []


datas = [
    (str(ROOT / "nikki" / "assets"), "nikki/assets"),
    (str(ROOT / ".env.example"), "."),
    (str(ROOT / "THIRD_PARTY_NOTICES.md"), "."),
    (str(ROOT / "LICENSE"), "."),
]
for _pkg in (
    "mediapipe",
    "faster_whisper",
    "speech_recognition",
    "ctranslate2",
    "litert_lm",
    "onnxruntime",
    "sounddevice",
    "mcp",
):
    datas += _safe_collect_data(_pkg)

binaries = []
for _bin_pkg in ("ctranslate2", "litert_lm", "onnxruntime"):
    binaries += _safe_collect_libs(_bin_pkg)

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
    "litert_lm",
    "onnxruntime",
    "playwright",
    "psutil",
    "pyperclip",
    "requests",
    "bs4",
    "lxml",
    "deep_translator",
    "huggingface_hub",
    "pydantic",
    "speech_recognition",
    "pyautogui",
    "mcp",
    "mcp.client.stdio",
    "nikki.core.mcp.servers.agent_browser_server",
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
        "win32com",
        "pythoncom",
        "pywintypes",
        "nikki.core.mcp.servers.windows_automation_server",
        "nikki.agent.drivers.rust_ctl",
    ]
    # Opt-in bundling for the clean-room MIT Nikki workspace sidecar (see THIRD_PARTY_NOTICES.md).
    # Set NIKKI_BUNDLE_CTL=1 to include nikki-ctl.exe in a build.
    _nikki_ctl_exe = ROOT / "native" / "target" / "release" / "nikki-ctl.exe"
    if os.environ.get("NIKKI_BUNDLE_CTL", "").strip() == "1" and _nikki_ctl_exe.is_file():
        binaries.append((str(_nikki_ctl_exe), "."))

excludes = [
    "phonemizer",
    "espeakng_loader",
    "jax",
    "jaxlib",
    "gradio",
    "pytest",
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
    "scipy",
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

UNUSED_QT_PATTERNS = [
    "qt6webengine",
    "qtwebengine",
    "qtwebengineprocess",
    "qml/qtwebengine",
    "qt6webchannel",
    "qtwebchannel",
    "qml/qtwebchannel",
    "qt6pdf",
    "qtpdf",
    "qml/qtpdf",
    "qt6charts",
    "qtcharts",
    "qml/qtcharts",
    "qt6datavisualization",
    "qtdatavisualization",
    "qml/qtdatavisualization",
    "qt6graphs",
    "qtgraphs",
    "qml/qtgraphs",
    "qt63d",
    "qt3d",
    "qml/qt3d",
    "qtwebengine_locales",
    "qtwebengine_devtools",
]

UNWANTED_CUDA_PATTERNS = [
    "cudnn_engines_precompiled",
]

UNWANTED_ASSET_PATTERNS = [
    "nikki/assets/art/",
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
    return not any(
        pat in dest for pat in (*UNWANTED_CUDA_PATTERNS, *UNUSED_QT_PATTERNS, *UNWANTED_ASSET_PATTERNS)
    )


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
    upx=(sys.platform == "win32"),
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
    upx=(sys.platform == "win32"),
    upx_exclude=[],
    name="Nikki_App",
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
