import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
mode = sys.argv[2]
os.environ["NIKKI_DATA_DIR"] = str(tree / "data")
sys.path.insert(0, str(tree))
from nikki.core import config  # noqa: E402

assert Path(config.DATA_DIR).resolve() == (tree / "data").resolve(), config.DATA_DIR
assert Path(config.__file__).resolve().is_relative_to(tree), config.__file__
from nikki.companion.reminders import ReminderStore  # noqa: E402

store = ReminderStore()
now = datetime.now()
if mode == "seed":
    out = {}
    out["due_live"] = store.add_at("P6R6 live due reminder", now + timedelta(seconds=float(sys.argv[3])), now=now)
    try:
        out["missed"] = store.add_at("P6R6 missed reminder", now - timedelta(hours=2), now=now - timedelta(hours=3))
    except Exception as exc:
        out["missed_error"] = f"{type(exc).__name__}: {exc}"
    print(json.dumps(out))
else:
    db = store._db
    rows = db.execute("SELECT id, what, status, due_at, snooze_count FROM reminders").fetchall()
    attempts = db.execute("SELECT * FROM reminder_delivery_attempts").fetchall() \
        if db.execute("SELECT name FROM sqlite_master WHERE name='reminder_delivery_attempts'").fetchone() else []
    print(json.dumps({"reminders": [dict(zip(("id", "what", "status", "due_at", "snooze_count"), r)) for r in rows],
                      "attempts": [list(a) for a in attempts]}, default=str, indent=1))
