"""Entry point for Nikki's desktop companion runtime.

Tap-to-talk is the default.  The opt-in ``NIKKI_WAKE_WORD`` monitor provides
persistent voice entry without creating a second command or policy path.
"""
from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from typing import Any, Optional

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
                    except Exception as _nikki_exc:
                        from nikki.core.app_log import report_error as _nikki_report_error
                        _nikki_report_error("main:44", _nikki_exc)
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
                        except Exception as _nikki_exc:
                            from nikki.core.app_log import report_error as _nikki_report_error
                            _nikki_report_error("main:64", _nikki_exc)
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

    if "--self-check" in sys.argv:
        from nikki.core import install_check
        return install_check.cli(sys.argv)

    if "--rollback-update" in sys.argv:
        from nikki.core import updater
        return updater.cli(sys.argv)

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
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("main:149", _nikki_exc)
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
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("main:161", _nikki_exc)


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
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("main:193", _nikki_exc)


LOCAL_API_BUS_EVENTS = (
    "coaching_overlay_show",
    "coaching_overlay_clear",
    "coaching_overlay_config",
    "sensitive_window",
    "mouse_override",
    "screen_visibility_changed",
    "kill_switch_triggered",
)


def _extract_shot_b64(shot: Any) -> Optional[str]:
    if shot is None:
        return None
    if isinstance(shot, Mapping):
        if not shot.get("ok", True):
            return None
        b64 = shot.get("image_b64") or shot.get("screenshot_b64")
        return str(b64) if b64 else None
    if not getattr(shot, "ok", False):
        return None
    data = getattr(shot, "data", None)
    if isinstance(data, Mapping):
        b64 = data.get("image_b64") or data.get("screenshot_b64")
        if b64:
            return str(b64)
    b64 = getattr(shot, "image_b64", None) or getattr(shot, "screenshot_b64", None)
    return str(b64) if b64 else None


def _make_thumbnail_getter():
    """Return a callable that captures a quick JPEG thumbnail from the active agent browser."""
    def _get_thumb() -> Optional[str]:
        try:
            import asyncio
            import inspect
            from nikki.agent import task_runner

            runner = task_runner.peek()
            if runner is None or not getattr(runner, "active", False):
                return None
            adapters = getattr(runner, "adapters", None) or {}
            browser = adapters.get("browser")
            if browser is None or not hasattr(browser, "screenshot"):
                return None
            fn = browser.screenshot
            kwargs: dict[str, Any] = {}
            try:
                sig = inspect.signature(fn)
                has_varkw = any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
                )
                if has_varkw or "full_page" in sig.parameters:
                    kwargs["full_page"] = False
                if has_varkw or "annotate" in sig.parameters:
                    kwargs["annotate"] = False
            except (TypeError, ValueError):
                pass
            shot = fn(**kwargs)
            if inspect.isawaitable(shot):
                loop = asyncio.new_event_loop()
                try:
                    shot = loop.run_until_complete(asyncio.wait_for(shot, timeout=2.0))
                finally:
                    loop.close()
            return _extract_shot_b64(shot)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("main:263", _nikki_exc)
            return None

    return _get_thumb


def wire_bus_to_local_api(bus: Any, server: Any) -> bool:
    """Subscribe LocalAPIServer forwarding handlers onto an EventBus-compatible bus."""
    if bus is None or server is None:
        return False
    app = getattr(server, "app", server)
    state = getattr(app, "state", None)
    if state is None:
        return False
    attach_bus = getattr(state, "attach_bus", None)
    if callable(attach_bus):
        return bool(attach_bus(bus))
    subscribe = getattr(bus, "subscribe", None)
    publish_event = getattr(state, "publish_event", None)
    if not callable(subscribe) or not callable(publish_event):
        return False
    seen = getattr(state, "_wired_buses", None)
    if seen is None:
        seen = set()
        state._wired_buses = seen
    bus_id = id(bus)
    if bus_id in seen:
        return False
    seen.add(bus_id)
    state.bus = bus
    state._bus_forwards_overlay = True
    for ev_name in LOCAL_API_BUS_EVENTS:
        def _forward(*args: Any, _ev: str = ev_name, **kwargs: Any) -> None:
            payload: dict[str, Any] = {}
            if args and isinstance(args[0], Mapping):
                payload.update(args[0])
            payload.update(kwargs)
            payload["type"] = _ev
            publish_event(payload)

        subscribe(ev_name, _forward)
    ensure = getattr(state, "ensure_listeners", None)
    if callable(ensure):
        subscribe("agent_task", lambda *_a, **_kw: ensure())
    return True


def _start_local_api(bus: Any = None):
    """Start the loopback HTTP/WebSocket control API if enabled, failing gracefully."""
    if os.environ.get("NIKKI_LOCAL_API", "true").strip().lower() in ("0", "false", "no", "off"):
        return None
    try:
        from nikki.api.app import start_local_api

        thumb_getter = _make_thumbnail_getter()
        srv = start_local_api(thumbnail_getter=thumb_getter)
        if srv is not None:
            if bus is not None:
                wire_bus_to_local_api(bus, srv)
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
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("main:336", _nikki_exc)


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
        app_log.install_qt_message_handler()
        app_log.install_asyncio_exception_handler()
        _settle_pending_update()
        crash_reporter.get_reporter().install()
        keystore.migrate_all_env_secrets()
        keystore.load_into_environ()

        ui_splash.step("Checking her memory…", 10)
        if not _check_database_on_startup():
            sys.exit(1)

        ui_splash.step("Checking your setup…", 15)
        _run_bootstrapper_if_needed()

        ui_splash.step("Waking up her brain…", 30)
        local_brain.start_in_background()
        from nikki.ai import cli_brain

        cli_brain.prewarm_in_background()

        try:
            ui_splash.step("Checking your PC…", 45)
            from nikki.core import resources
            print(f"Nikki: running the {resources.describe()}", flush=True)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("main:386", _nikki_exc)

        ui_splash.step("Getting Nikki ready…", 55)
        api_server = _start_local_api()
        import nikki.ui.bubble as _bubble_mod
        from nikki.ui.bubble import run

        if api_server is not None and callable(getattr(_bubble_mod, "_wire_bus_to_local_api", None)):
            _orig_wire = _bubble_mod._wire_bus_to_local_api

            def _wire_with_skydive_events(worker, server, _orig=_orig_wire):
                _orig(worker, server)
                wire_bus_to_local_api(getattr(worker, "bus", None), server)

            _bubble_mod._wire_bus_to_local_api = _wire_with_skydive_events

        from nikki.core import warmup_scheduler

        warmup_scheduler.set_brain_prep_hook(_prepare_brain)
        try:
            run()
        finally:
            warmup_scheduler.clear_brain_prep_hook()
            _stop_local_api(api_server)
            try:
                local_brain.stop()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("main:413", _nikki_exc)
            try:
                from nikki.ai import ollama_client

                ollama_client.unload_used_models()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("main:419", _nikki_exc)
            try:
                single_instance._release()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("main:423", _nikki_exc)
    except SystemExit:
        raise
    except Exception as exc:
        _report_startup_crash(exc)
        sys.exit(1)
    os._exit(0)


def _show_startup_notice(title: str, text: str, *, error: bool) -> None:
    print(f"Nikki: {text}", file=sys.stderr if error else sys.stdout, flush=True)
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox

        if QApplication.instance() is not None:
            try:
                from nikki.ui import ui_splash

                splash = ui_splash.current()
                if splash is not None:
                    splash.hide()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("main:445", _nikki_exc)
            (QMessageBox.critical if error else QMessageBox.warning)(None, title, text)
            return
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("main:449", _nikki_exc)
    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, text, title, 0x10 if error else 0x30)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("main:456", _nikki_exc)


def _check_database_on_startup() -> bool:
    from nikki.core import app_log, db, db_recovery

    if not db.sqlite_memory_enabled():
        return True
    try:
        outcome = db_recovery.check_and_recover()
    except Exception as exc:
        app_log.get("db").error("Startup database check failed (%s)", type(exc).__name__)
        return True
    if outcome.needs_notice:
        _show_startup_notice(
            "Nikki can't start" if not outcome.usable else "Nikki recovered her memory",
            outcome.message(),
            error=not outcome.usable,
        )
    if outcome.usable:
        db_recovery.save_last_good_in_background()
    return outcome.usable


def _settle_pending_update() -> dict | None:
    """Tell the user how an update started by the last run ended. Imports the
    updater only when its marker exists, so normal starts pay nothing."""
    from nikki.core import config

    if not (config.DATA_DIR / "update_pending.json").is_file():
        return None
    from nikki.core import app_log
    try:
        from nikki.core import updater

        result = updater.reconcile_pending_update()
    except Exception as exc:
        app_log.get("updater").error("Could not settle the pending update (%s)", type(exc).__name__)
        return None
    if not result:
        return None
    status = result.get("status")
    app_log.get("updater").info("Update %s -> %s: %s", result.get("from_version"), result.get("to_version"), status)
    try:
        from nikki.ui import ui_toast

        if status == "applied":
            ui_toast.post(f"Nikki {result.get('to_version')} is installed",
                          "Your settings and memories came across. A copy from before the update is kept.",
                          "info", "green", 8000)
        elif status == "not_applied":
            ui_toast.post("The update didn't finish",
                          f"Nikki {result.get('from_version')} is still installed and your data is unchanged.",
                          "info", "orange", 10000)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("main:511", _nikki_exc)
    return result


def _prepare_brain() -> None:
    """Background: see which brain Nikki can reach. When there is none it also
    goes to data/nikki.log, since pythonw (start_nikki.bat) has no console."""
    from nikki.ai import cli_brain, llm, local_brain, ollama_client, request_router
    from nikki.core import app_log

    tools = ollama_client.repick_tools_model()
    if request_router.enabled():
        request_router.warm()
    url = os.getenv("NIKKI_LLM_BASE_URL", "").strip()
    ollama_down = ollama_client.is_ollama_url(url) and not ollama_client.is_running(url)
    if local_brain.enabled() or cli_brain.ready() or (llm.available() and not ollama_down):
        print(f"Nikki: brain ready to use, tools on {tools or 'the chat brain'}", flush=True)
        return
    status = "Ollama isn't running, so there is no brain to talk to" if ollama_down else "no brain is connected"
    print(f"Nikki: {status}", flush=True)
    app_log.get("brain").warning(status)
    from nikki.ui import ui_toast

    ui_toast.post("Nikki is in basic mode",
                  "Open the Ollama app, or connect another brain in Nikki Hub, AI Brain." if ollama_down
                  else "She still runs her commands. Connect a brain in Nikki Hub, AI Brain.",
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
