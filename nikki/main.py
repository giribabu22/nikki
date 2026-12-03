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
        for sub in ("torch/lib", "_internal/torch/lib", ""):
            p = os.path.join(bundle_dir, *sub.split("/")) if sub else bundle_dir
            if os.path.isdir(p):
                try:
                    os.add_dll_directory(p)
                except Exception:
                    pass
                os.environ["PATH"] = p + os.pathsep + os.environ.get("PATH", "")
        import tempfile
        for candidate in [
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "Nikki", "packages"),
            os.path.join(os.path.expanduser("~"), ".nikki", "packages"),
            os.path.join(tempfile.gettempdir(), "Nikki", "packages"),
        ]:
            if os.path.isdir(candidate):
                if candidate not in sys.path:
                    sys.path.insert(0, candidate)
                for sub in ("torch/lib", ""):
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

os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.window=false")

try:
    from PySide6.QtGui import QSurfaceFormat
    _fmt = QSurfaceFormat()
    _fmt.setAlphaBufferSize(8)
    _fmt.setDepthBufferSize(24)
    _fmt.setStencilBufferSize(8)
    try:
        from nikki.core import resources as _resources
        _fmt.setSamples(_resources.pick(low=0, balanced=4))
    except Exception:
        _fmt.setSamples(4)
    _fmt.setSwapInterval(1)
    QSurfaceFormat.setDefaultFormat(_fmt)
except Exception:
    pass

from nikki.ai import local_brain
from nikki.core import app_log, crash_reporter, keystore, single_instance
from nikki.ui.bubble import run


def main() -> None:
    if "--bootstrap" in sys.argv:
        try:
            from scripts import bootstrap_dependencies
            success = bootstrap_dependencies.bootstrap()
            sys.exit(0 if success else 1)
        except Exception as exc:
            print(f"Nikki: bootstrap failed ({exc})", file=sys.stderr)
            sys.exit(1)

    if "--local-brain-server" in sys.argv or ("-m" in sys.argv and "nikki.ai.local_llm_server" in sys.argv):
        from nikki.ai import local_llm_server
        args = [a for a in sys.argv[1:] if a not in ("--local-brain-server", "-m", "nikki.ai.local_llm_server")]
        sys.exit(local_llm_server.main(args))

    from nikki.core import supervisor

    if supervisor.wanted():
        sys.exit(supervisor.run())

    single_instance.acquire_or_exit()
    from nikki.ui import ui_splash, ui_toast

    ui_splash.start("Starting…")
    ui_toast.install()
    app_log.setup()
    crash_reporter.get_reporter().install()
    keystore.migrate_env_key()
    keystore.load_into_environ()

    ui_splash.step("Checking your setup…", 15)
    _run_bootstrapper_if_needed()

    import threading
    threading.Thread(target=_prepare_brain, name="nikki-brain-setup", daemon=True).start()

    ui_splash.step("Waking up her brain…", 30)
    local_brain.start()

    try:
        ui_splash.step("Loading voice and speech…", 45)
        from nikki.core import resources
        from nikki.interaction import stt, tts
        print(f"Nikki: running the {resources.describe()}", flush=True)
        print("Nikki: Pre-warming voice & speech services...", flush=True)
        stt.preload()
        if not resources.is_low():
            tts._ensure_worker()
        print("Nikki: Services ready. Launching desktop avatar...", flush=True)
    except Exception:
        pass

    ui_splash.step("Getting Nikki ready…", 60)
    run()
    try:
        local_brain.stop()
    except Exception:
        pass
    os._exit(0)


def _prepare_brain() -> None:
    """Background: start a local Ollama and pick an installed model. Anything
    short of ready also goes to data/nikki.log, since pythonw (start_nikki.bat)
    has no console for the print."""
    from nikki.ai import ollama_manager
    status = ollama_manager.prepare_brain()
    print(f"Nikki: {status}", flush=True)
    if not status.startswith(("brain: Ollama ready", "brain: not using")):
        app_log.get("brain").warning(status)
        from nikki.ui import ui_toast

        ui_toast.post("Nikki is in basic mode", "She still runs her commands. Connect a brain in Nikki Hub, AI Brain.",
                      "brain", "orange", 8000)


def _run_bootstrapper_if_needed() -> None:
    """If this is a slim/lightweight install and ML packages are missing,
    trigger the in-app bootstrap downloader dialog."""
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
        import importlib.util
        spec = importlib.util.spec_from_file_location("bootstrap_dependencies", bootstrap_script)
        bootstrap = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bootstrap)
        if bootstrap.needs_bootstrap():
            from nikki.ui.ui_model_downloader import _run_bootstrap_downloader
            _run_bootstrap_downloader(bootstrap)
    except Exception as exc:
        print(f"Nikki: bootstrap check skipped ({exc})", flush=True)


if __name__ == "__main__":
    main()
