import json
import sqlite3
import sys
from pathlib import Path

data = Path(sys.argv[1])
words = sys.argv[2].split(",")
hits = {}
for p in data.rglob("*"):
    if p.is_file():
        b = p.read_bytes().lower()
        for w in words:
            if w.encode() in b or w.encode("utf-16-le") in b:
                hits.setdefault(w, []).append(str(p.relative_to(data)))
tables = {}
for db in data.rglob("*.db"):
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        for (t,) in con.execute("select name from sqlite_master where type='table'"):
            try:
                rows = con.execute(f'select * from "{t}"').fetchall()
            except sqlite3.Error:
                continue
            for w in words:
                n = sum(1 for r in rows if w in json.dumps(r, default=str).lower())
                if n:
                    tables.setdefault(w, []).append(f"{db.name}:{t}={n}")
        con.close()
    except sqlite3.Error as exc:
        tables.setdefault("_err", []).append(f"{db.name}:{exc}")
print(json.dumps({"files": hits, "live_rows": tables}, indent=1))
