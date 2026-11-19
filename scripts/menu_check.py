"""Triggers every entry of Nikki's real right-click menu, offscreen.

  python scripts/menu_check.py .
  NIKKI_UI_AUTOMATION=true python scripts/menu_check.py .   (Inside Apps in its "on" state)

Real BrowserWorker + Bubble (never started: no mic loop, no background
threads), temp data dir, no AI key, no voice. Modal dialogs return at once;
anything that would open a browser, hit the network, use the camera or quit
is recorded instead of run. Entries that start the camera (gesture control,
hand play and its mode picks, which start hand play) are checked for wiring
only. Reports, per entry: OK, the command it sends and
the intent that command reaches, or the exception its handler raised.
"""
import os
import sys
import tempfile
import traceback

REPO = os.path.abspath(sys.argv[1])
os.environ.update(
    QT_QPA_PLATFORM="offscreen",
    NIKKI_DATA_DIR=tempfile.mkdtemp(prefix="nikki-menu-check-"),
    NIKKI_LLM_API_KEY="",
    NIKKI_AUTH_REQUIRED="false",
)
sys.path.insert(0, REPO)
os.chdir(REPO)

from PySide6.QtWidgets import QApplication, QDialog, QInputDialog, QMessageBox  # noqa: E402

app = QApplication([])

from nikki.interaction import tts  # noqa: E402

tts._HAS_OMNIVOICE = False
tts._LIGHT_VOICE = False
tts._OMNIVOICE_MISSING = "menu check"
spoken = []
tts.add_said_listener(lambda text, mood=None, priority=None: spoken.append(text))

# Side effects to record instead of perform.
recorded = []


def recorder(name):
    def fake(*args, **kwargs):
        recorded.append(name)
    return fake


QMessageBox.exec = lambda self: recorded.append(f"messagebox:{self.windowTitle()}") or 0
QDialog.exec = lambda self: recorded.append(f"dialog:{self.windowTitle()}") or 0
QInputDialog.getText = staticmethod(lambda *a, **k: ("", False))
import webbrowser  # noqa: E402

webbrowser.open = recorder("webbrowser.open")
from nikki.companion import info  # noqa: E402

info.open_gold_dashboard = recorder("gold dashboard (browser)")
info.gold_opportunity = recorder("gold_opportunity (network)")

from nikki.core.intents import REGISTRY  # noqa: E402
from nikki.automation import commands  # noqa: E402,F401  (registers intents)
from nikki.ui import bubble as ui  # noqa: E402

from nikki.avatar import sprites  # noqa: E402
from nikki.core.bus import EventBus  # noqa: E402

# Same construction as bubble.run(), minus worker.start() (no mic loop).
worker = ui.BrowserWorker(EventBus())
sprites.set_skin(worker.state.appearance.skin_name)
submitted = []
worker.submit_command = submitted.append  # queue nothing: commands are checked, not run
bubble = ui.Bubble(worker)
QApplication.quit = staticmethod(recorder("app.quit"))
print("built the real worker and window", flush=True)

# Only now: errors raised inside menu handlers are recorded, not printed.
errors = []
_hook = sys.excepthook


def capture(exc_type, exc, tb):
    errors.append("".join(traceback.format_exception(exc_type, exc, tb)))


sys.excepthook = capture

# Methods that start the camera, re-enroll the face, or quit: checked for
# wiring only, never run.
NOT_RUN = {"Start gesture control", "Stop gesture control", "Re-enroll face", "Quit",
           "Start hand play", "Stop hand play"}


def walk(menu, path=()):
    for action in menu.actions():
        if action.isSeparator():
            continue
        label = action.text()
        sub = action.menu()
        if sub is not None:
            sub.aboutToShow.emit()  # menus that fill themselves on open
            yield from walk(sub, path + (label,))
        else:
            yield path + (label,), action


results = []
for path, action in walk(bubble._menu):
    name = " > ".join(path)
    if path[-1] in NOT_RUN or path[0] == "Hand play mode":  # a mode pick starts hand play
        results.append((name, "wired (not run: camera/face/quit)", ""))
        continue
    if not action.isEnabled():
        results.append((name, "disabled label", ""))
        continue
    before_err, before_cmd, before_rec = len(errors), len(submitted), len(recorded)
    action.trigger()
    app.processEvents()
    if len(errors) > before_err:
        results.append((name, "ERROR", errors[-1].strip().splitlines()[-1]))
        continue
    sent = submitted[before_cmd:]
    did = recorded[before_rec:]
    if sent:
        for phrase in sent:
            match = REGISTRY.match(phrase)
            results.append((name, "command", f'"{phrase}" -> {match[0].name if match else "NO INTENT (falls to AI/canned)"}'))
    else:
        results.append((name, "OK", ", ".join(did)))

sys.excepthook = _hook
width = max(len(r[0]) for r in results)
for name, status, detail in results:
    print(f"{name:<{width}}  {status:<34} {detail}")
bad = [r for r in results if r[1] == "ERROR" or "NO INTENT" in r[2]]
print(f"\n{len(results)} entries, {len(bad)} problems")
for name, status, detail in bad:
    print("PROBLEM:", name, "|", detail)
