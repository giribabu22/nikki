"""Entry point. Launches the floating tap-to-talk bubble (nikki/ui/bubble.py) --
Nikki's only interface now. The earlier always-listening console loop is
gone: that design polled the microphone in a loop forever, which is why the
mic-in-use indicator used to flicker on/off every few seconds. Tap-to-talk
means the mic only opens for the few seconds after you click the bubble.
"""
from __future__ import annotations

import os
import sys

def _reexec_venv_if_needed() -> None:
    """Hand over to the project's .venv when started with another Python.
    Compares paths only: the old check imported torch here, which cost ~2.5 s
    on the main thread before any window could appear."""
    if getattr(sys, "frozen", False):
        bundle_dir = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
        exe_dir = os.path.dirname(sys.executable)
        dll_subdirs = (
            "",
            "_internal",
            "litert_lm",
            "_internal/litert_lm",
            "ctranslate2",
            "_internal/ctranslate2",
            "onnxruntime/capi",
            "_internal/onnxruntime/capi",
            "espeakng_loader",
            "_internal/espeakng_loader",
            "_sounddevice_data/portaudio-binaries",
            "torch/lib",
            "_internal/torch/lib",
        )
        seen_dirs: set[str] = set()
        for root_dir in (bundle_dir, exe_dir):
            for sub in dll_subdirs:
                p = os.path.join(root_dir, *sub.split("/")) if sub else root_dir
                norm = os.path.normcase(os.path.abspath(p))
                if norm not in seen_dirs and os.path.isdir(p):
                    seen_dirs.add(norm)
                    try:
                        os.add_dll_directory(p)
                    except Exception:
                        pass
                    os.environ["PATH"] = p + os.pathsep + os.environ.get("PATH", "")
        import tempfile
        writable = os.environ.get("NIKKI_WRITABLE_ROOT", "")
        local_app = os.environ.get("LOCALAPPDATA", "")
        for candidate in [
            os.path.join(writable, "packages") if writable else "",
            os.path.join(local_app, "Nikki", "packages") if local_app else "",
            os.path.join(os.path.expanduser("~"), ".nikki", "packages"),
            os.path.join(tempfile.gettempdir(), "Nikki", "packages"),
        ]:
            if candidate and os.path.isdir(candidate):
                if candidate not in sys.path:
                    sys.path.insert(0, candidate)
                for sub in ("torch/lib", "ctranslate2", "onnxruntime/capi", "espeakng_loader", ""):
                    p = os.path.join(candidate, *sub.split("/")) if sub else candidate
                    if os.path.isdir(p):
                        try:
                            os.add_dll_directory(p)
                        except Exception:
                            pass
                        os.environ["PATH"] = p + os.pathsep + os.environ.get("PATH", "")
        return
    base_dir = os.path.dirname(os.path.abspath(__file__))
    venv_dir = os.path.join(base_dir, ".venv")
    venv_py = os.path.join(venv_dir, "Scripts", "python.exe")
    if not os.path.isfile(venv_py) or os.path.normcase(os.path.abspath(sys.prefix)) == os.path.normcase(venv_dir):
        return
    import subprocess
    sys.exit(subprocess.call([venv_py] + sys.argv))

_reexec_venv_if_needed()

_base_dir = os.path.dirname(os.path.abspath(__file__))
_site_packages = os.path.join(_base_dir, ".venv", "Lib", "site-packages")
if os.path.isdir(_site_packages):
    if _site_packages in sys.path:
        sys.path.remove(_site_packages)
    sys.path.insert(0, _site_packages)
if "" in sys.path:
    sys.path.remove("")
    sys.path.append("")
if _base_dir in sys.path:
    sys.path.remove(_base_dir)
    sys.path.append(_base_dir)


def _extract_flag_module(argv: list[str], flag: str) -> str | None:
    if flag not in argv:
        return None
    idx = argv.index(flag)
    return argv[idx + 1] if idx + 1 < len(argv) else None


def _dispatch_headless_subprocess() -> int | None:
    """Handle frozen/direct subprocess modes without booting GUI, QML, or single_instance."""
    if "--bootstrap" in sys.argv:
        try:
            from scripts import bootstrap_dependencies
            success = bootstrap_dependencies.bootstrap()
            return 0 if success else 1
        except Exception as exc:
            print(f"Nikki: bootstrap failed ({exc})", file=sys.stderr)
            return 1

    if "--local-brain-server" in sys.argv or ("-m" in sys.argv and "nikki.ai.local_llm_server" in sys.argv):
        from nikki.ai import local_llm_server
        args = [a for a in sys.argv[1:] if a not in ("--local-brain-server", "-u", "-m", "nikki.ai.local_llm_server")]
        return int(local_llm_server.main(args) or 0)

    mcp_mod = _extract_flag_module(sys.argv, "--mcp-server")
    if mcp_mod is None:
        m_mod = _extract_flag_module(sys.argv, "-m")
        if m_mod and m_mod.startswith("nikki.core.mcp.servers."):
            mcp_mod = m_mod
    if mcp_mod:
        allowed_prefixes = ("nikki.core.mcp.servers.",)
        if not mcp_mod.startswith(allowed_prefixes):
            print(f"Nikki: disallowed MCP module '{mcp_mod}'", file=sys.stderr)
            return 1
        import runpy
        sys.argv = [mcp_mod]
        runpy.run_module(mcp_mod, run_name="__main__", alter_sys=True)
        return 0
    return None


def _report_startup_crash(exc: BaseException) -> None:
    import traceback
    tb = traceback.format_exc()
    try:
        from nikki.core import config
        log_path = config.DATA_DIR / "nikki.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(f"\n[STARTUP CRASH] {type(exc).__name__}: {exc}\n{tb}\n")
    except Exception:
        pass
    print(tb, file=sys.stderr, flush=True)
    if os.name == "nt" and getattr(sys, "frozen", False):
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                0,
                f"Nikki failed to start ({type(exc).__name__}: {exc}).\nSee data/nikki.log for details.",
                "Nikki Startup Error",
                0x10,
            )
        except Exception:
            pass


def _prefer_xwayland(env: dict | None = None, platform: str = sys.platform) -> None:
    """Wayland does not let an app place its own windows or keep them on
    top, and Nikki floats over the desktop. Where X11 runs alongside it
    (XWayland), Qt uses X11; a QT_QPA_PLATFORM set by hand wins."""
    env = os.environ if env is None else env
    if not platform.startswith("linux") or env.get("QT_QPA_PLATFORM"):
        return
    on_wayland = bool(env.get("WAYLAND_DISPLAY")) or env.get("XDG_SESSION_TYPE", "").lower() == "wayland"
    if on_wayland and env.get("DISPLAY"):
        env["QT_QPA_PLATFORM"] = "xcb"


def _configure_qt_surface() -> None:
    _prefer_xwayland()
    os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.window=false")
    try:
        from PySide6.QtGui import QSurfaceFormat
        fmt = QSurfaceFormat()
        fmt.setAlphaBufferSize(8)
        fmt.setDepthBufferSize(24)
        fmt.setStencilBufferSize(8)
        try:
            from nikki.core import resources as _resources
            fmt.setSamples(_resources.pick(low=0, balanced=4))
        except Exception:
            fmt.setSamples(4)
        fmt.setSwapInterval(1)
        QSurfaceFormat.setDefaultFormat(fmt)
    except Exception:
        pass


def _start_local_api():
    """Start the loopback HTTP/WebSocket control API if enabled, failing gracefully."""
    try:
        from nikki.api.app import start_local_api

        srv = start_local_api()
        if srv is not None:
            print(f"Nikki: local API listening on http://{srv.host}:{srv.port}", flush=True)
        return srv
    except Exception as exc:
        print(f"Nikki: local API unavailable ({exc})", flush=True)
        return None


def _stop_local_api(server) -> None:
    if server is None:
        return
    try:
        from nikki.api.app import stop_local_api

        stop_local_api(server)
    except Exception:
        pass


def main() -> None:
    headless_rc = _dispatch_headless_subprocess()
    if headless_rc is not None:
        sys.exit(headless_rc)

    from nikki.core import supervisor

    if supervisor.wanted():
        sys.exit(supervisor.run())

    try:
        _configure_qt_surface()
        from nikki.core import app_log, crash_reporter, keystore, single_instance

        single_instance.acquire_or_exit()
        from nikki.ui import ui_splash, ui_toast

        ui_splash.start("Starting…")
        ui_toast.install()
        from nikki.ai import local_brain

        app_log.setup()
        crash_reporter.get_reporter().install()
        keystore.migrate_env_key()
        keystore.migrate_env_key(name=keystore.PASSPHRASE_KEY)
        keystore.load_into_environ()

        ui_splash.step("Checking your setup…", 15)
        _run_bootstrapper_if_needed()

        import threading
        threading.Thread(target=_prepare_brain, name="nikki-brain-setup", daemon=True).start()

        ui_splash.step("Waking up her brain…", 30)
        local_brain.start()

        try:
            ui_splash.step("Checking your PC…", 45)
            from nikki.core import resources
            print(f"Nikki: running the {resources.describe()}", flush=True)
        except Exception:
            pass

        ui_splash.step("Getting Nikki ready…", 55)
        api_server = _start_local_api()
        from nikki.ui.bubble import run

        try:
            run()
        finally:
            _stop_local_api(api_server)
            try:
                local_brain.stop()
            except Exception:
                pass
    except SystemExit:
        raise
    except Exception as exc:
        _report_startup_crash(exc)
        sys.exit(1)
    os._exit(0)


def _prepare_brain() -> None:
    """Background: start a local Ollama and pick an installed model. Anything
    short of ready also goes to data/nikki.log, since pythonw (start_nikki.bat)
    has no console for the print."""
    from nikki.ai import ollama_manager
    from nikki.core import app_log
    status = ollama_manager.prepare_brain()
    print(f"Nikki: {status}", flush=True)
    from nikki.ai import request_router

    if request_router.enabled():
        request_router.warm()
    if not status.startswith(("brain: Ollama ready", "brain: not using")):
        app_log.get("brain").warning(status)
        from nikki.ui import ui_toast

        ui_toast.post("Nikki is in basic mode", "She still runs her commands. Connect a brain in Nikki Hub, AI Brain.",
                      "brain", "orange", 8000)


def _run_bootstrapper_if_needed() -> None:
    """If this is a slim/lightweight install and ML packages are missing,
    trigger the in-app bootstrap downloader dialog."""
    import importlib.util

    bootstrap_script = None
    if getattr(sys, "frozen", False):
        bases = [
            getattr(sys, "_MEIPASS", None),
            os.path.join(os.path.dirname(sys.executable), "_internal"),
            os.path.dirname(sys.executable),
        ]
        for base in bases:
            if not base:
                continue
            candidate = os.path.join(base, "scripts", "bootstrap_dependencies.py")
            if os.path.isfile(candidate):
                bootstrap_script = candidate
                break

    if bootstrap_script is None:
        return

    try:
        spec = importlib.util.spec_from_file_location("bootstrap_dependencies", bootstrap_script)
        bootstrap = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bootstrap)
        if bootstrap.needs_bootstrap() and not bootstrap.skipped():
            from nikki.ui.ui_model_downloader import _run_bootstrap_downloader
            _run_bootstrap_downloader(bootstrap)
    except Exception as exc:
        print(f"Nikki: bootstrap check skipped ({exc})", flush=True)


if __name__ == "__main__":
    main()
