import json
import os
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(r"C:\Users\durga\Desktop\my-world\nikki")
scratch = Path(tempfile.mkdtemp(prefix="p6r6-qml-"))
(scratch / "data").mkdir()
os.environ["NIKKI_DATA_DIR"] = str(scratch / "data")
sys.path.insert(0, str(REPO))
from nikki.core import config, keystore  # noqa: E402

assert Path(config.DATA_DIR).resolve() == (scratch / "data").resolve()
keystore.ENV_PATH = scratch / ".env"
config.WRITABLE_ROOT = scratch

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

app = QApplication(sys.argv[:1])
from nikki.avatar import avatar_3d  # noqa: E402

T0 = time.perf_counter()
marks = {}
gaps = []
last = [time.perf_counter()]


def now():
    return round(time.perf_counter() - T0, 3)


def beat():
    t = time.perf_counter()
    gap = t - last[0]
    if gap > 0.1:
        gaps.append({"end": round(t - T0, 3), "gap_s": round(gap, 3)})
    last[0] = t


hb = QTimer(); hb.setInterval(5); hb.timeout.connect(beat); hb.start()
companion = QWidget(); companion.resize(340, 440); companion.move(40, 40)
frames = []


def on_ready():
    marks["scene_ready"] = now()
    win = view.quickWindow()
    if win is not None:
        win.frameSwapped.connect(lambda: frames.append(now()) if len(frames) < 5 else None)


def on_error(msg):
    marks["error"] = msg


def start():
    global view
    marks["construct_start"] = now()
    view = avatar_3d.Avatar3DView(companion, model_type="michelle", on_ready=on_ready, on_error=on_error)
    marks["construct_end"] = now()
    view.resize(340, 440); view.move(400, 40); view.show()
    marks["shown"] = now()


QTimer.singleShot(300, start)


def finish():
    def phase(t):
        for name, a, b in (("construct+wrapper", marks.get("construct_start"), marks.get("construct_end")),
                           ("loader_until_ready", marks.get("construct_end"), marks.get("scene_ready")),
                           ("ready_until_first_frame", marks.get("scene_ready"), frames[0] if frames else None)):
            if a is not None and b is not None and a - 0.05 <= t <= b + 0.05:
                return name
        return "after_first_frame" if frames and t > frames[0] else "other"
    for g in gaps:
        g["phase"] = phase(g["end"])
    out = {"marks": marks, "first_frames": frames, "gaps_over_100ms": gaps,
           "max_gap_s": max((g["gap_s"] for g in gaps), default=0.0)}
    print(json.dumps(out))
    view.close(); app.quit()


def poll():
    if (len(frames) >= 3 and time.perf_counter() - T0 > (frames[0] + 3)) or now() > 90 or "error" in marks:
        finish()
    else:
        QTimer.singleShot(200, poll)


QTimer.singleShot(500, poll)
app.exec()
