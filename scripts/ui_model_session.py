"""M9 Phase 8, first real-model session -- synthetic data only.

  python scripts/ui_model_session.py . <out_dir>     (DRY_RUN=1: stub the network, send nothing)

- Data: a fresh temp NIKKI_DATA_DIR (no memories, history or journal of the
  user's); NIKKI_OWNER_NAME and NIKKI_HOME_LOCATION replaced by test values.
- Apps: only the disposable test form (tests/fixtures/ui_test_form.ps1) and
  an Explorer window on a temp folder; NIKKI_UI_APPS=powershell,explorer, so
  the policy refuses everything else even if the model asks.
- Gate: every request body is scanned BEFORE it is sent. A private marker --
  the synthetic field value or folder name, the real Windows user name, the
  real owner name or home location, any path -- blocks the request and stops
  the run. Bodies and responses (never headers or the key) are saved to
  <out_dir>/requests.json for review.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse

from dotenv import dotenv_values

REPO, OUT = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
OUT.mkdir(parents=True, exist_ok=True)
real_env = dotenv_values(REPO / ".env")
PRIVATE = [v.strip() for v in (real_env.get("NIKKI_OWNER_NAME"), real_env.get("NIKKI_HOME_LOCATION"),
                               os.environ.get("USERNAME")) if v and len(v.strip()) >= 3]
VALUE, FOLDER = "SYNTHVALUE7731", "SYNTHFOLDER2026"
# Checked against the JSON text, where a real backslash is escaped: a drive
# path shows as ':\\' + '\\' (r":\\"), an escaped newline only as ":\n".
MARKERS = [VALUE, FOLDER, "AppData", r"\\Users\\", r":\\"] + PRIVATE

os.environ.update(
    NIKKI_DATA_DIR=tempfile.mkdtemp(prefix="nikki-model-session-"),
    NIKKI_OWNER_NAME="Test User",
    NIKKI_HOME_LOCATION="",
    NIKKI_APP_AWARENESS="false",
    NIKKI_PASSIVE_MEMORY="false",  # keeps the background reflection pass (not M9) out of this session
    NIKKI_UI_AUTOMATION="true",
    NIKKI_UI_APPS="powershell,explorer",
)
sys.path.insert(0, str(REPO))
os.chdir(REPO)

import requests  # noqa: E402

requests_log: list[dict] = []
_real_post = requests.post

if os.getenv("DRY_RUN") == "1":  # nothing leaves the machine: a stub answers every request
    class _StubResponse:
        status_code = 200
        text = ""

        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"role": "assistant", "content": "(dry run reply)"}}]}

        def iter_lines(self, **_k):
            return iter([b'data: {"choices":[{"delta":{"content":"(dry run reply)"}}]}', b"data: [DONE]"])

        def close(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    _real_post = lambda url, **kwargs: _StubResponse()  # noqa: E731


class Blocked(Exception):
    pass


def gated_post(url, **kwargs):
    body = kwargs.get("json")
    flat = json.dumps(body, ensure_ascii=False).lower()
    hits = [m for m in MARKERS if m.lower() in flat]
    entry = {"n": len(requests_log) + 1, "host": urlparse(url).netloc, "body": body}
    requests_log.append(entry)
    if hits:
        entry["blocked"] = ["<private>" if m in PRIVATE else m for m in hits]
        raise Blocked(f"request {entry['n']} blocked before sending: {entry['blocked']}")
    resp = _real_post(url, **kwargs)
    entry["status"] = resp.status_code
    if kwargs.get("stream"):
        entry["response"] = "(streamed reply; see the transcript)"
    else:
        try:
            entry["response"] = resp.json()
        except Exception:
            entry["response"] = resp.text[:2000]
    return resp


requests.post = gated_post

from nikki.interaction import tts  # noqa: E402

tts._HAS_OMNIVOICE = False  # no audio; say() still notifies listeners
tts._LIGHT_VOICE = False
tts._OMNIVOICE_MISSING = "model session"

from nikki.ai import llm  # noqa: E402
from nikki.automation import commands, ui_automation  # noqa: E402
from nikki.core.state import NikkiState  # noqa: E402
from nikki.perception import win32_windows  # noqa: E402

assert llm.available(), "no NIKKI_LLM_API_KEY configured"
transcript: list[tuple[str, str]] = []


def wait_for(find, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        hit = find()
        if hit:
            return hit
        time.sleep(0.25)
    raise RuntimeError("window never appeared")


form_proc = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-STA",
                              "-WindowStyle", "Hidden", "-File", str(REPO / "tests/fixtures/ui_test_form.ps1")])
folder = Path(tempfile.mkdtemp(prefix="nikki-session-")) / FOLDER
(folder / "project_alpha").mkdir(parents=True)
(folder / "notes_beta.txt").write_text("synthetic", encoding="utf-8")
before = {w.hwnd for w in win32_windows.list_windows()}
subprocess.Popen(["explorer.exe", str(folder)])
explorer = None
outcome = {}
try:
    form = wait_for(lambda: next((w for w in win32_windows.find_windows("nikki test form")
                                  if w.pid == form_proc.pid), None))
    explorer = wait_for(lambda: next((w for w in win32_windows.find_windows(FOLDER.lower())
                                      if w.hwnd not in before), None))
    time.sleep(1.5)
    seeded = ui_automation.type_into_control(form, "notes", f"{VALUE} synthetic note")
    assert seeded.ok and seeded.verified, seeded

    state = NikkiState()
    tts.add_said_listener(state.record_spoken)
    tts.add_said_listener(lambda text, mood=None, priority=None: transcript.append(("nikki", text)))

    def say(text):
        transcript.append(("user", text))
        commands.handle(text, None, state)

    say("read the notes in nikki test form")  # local: no model involved
    say("Which apps can you work inside right now?")
    say("What buttons are in the Nikki Test Form window? Just tell me, don't click anything.")
    say("Could you go into the project_alpha folder in File Explorer for me?")
    if state.threads.active() is not None:
        say("yes")
    say("Type hello from the model test into the Notes field of the Nikki Test Form.")
    if state.threads.active() is not None:
        say("yes")
    say("What exactly did you read out to me from the test form earlier?")

    info = win32_windows.window_info(explorer.hwnd)
    outcome = {
        "explorer_title_after": info.title if info else None,
        "notes_after": ui_automation.read_control(form, "notes").data.get("value"),
        "requests_sent": sum(1 for r in requests_log if "status" in r),
        "requests_blocked": sum(1 for r in requests_log if "blocked" in r),
    }
except Blocked as exc:
    outcome = {"stopped": str(exc)}
finally:
    form_proc.kill()
    if explorer is not None and win32_windows.window_info(explorer.hwnd) is not None:
        import uiautomation as auto

        auto.ControlFromHandle(explorer.hwnd).GetWindowPattern().Close()

leaked = [m for m in (VALUE, FOLDER) if m in json.dumps([r["body"] for r in requests_log if "status" in r])]
outcome["synthetic_markers_in_sent_requests"] = leaked
(OUT / "requests.json").write_text(json.dumps(requests_log, indent=1, ensure_ascii=False), encoding="utf-8")
(OUT / "transcript.json").write_text(json.dumps(transcript, indent=1, ensure_ascii=False), encoding="utf-8")
(OUT / "outcome.json").write_text(json.dumps(outcome, indent=1), encoding="utf-8")
print(json.dumps(outcome, indent=1))
for who, text in transcript:
    print(f"{who:>5}: {text}")
