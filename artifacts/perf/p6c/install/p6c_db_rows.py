import json
import sqlite3
import sys
import time

mode, path = sys.argv[1], sys.argv[2]
assert "scratchpad" in path, path

if mode == "seed":
    con = sqlite3.connect(path)
    now = time.time()
    con.execute(
        "INSERT OR REPLACE INTO memories (id, content, predicate, value, created_at, updated_at) VALUES (?,?,?,?,?,?)",
        ("p6c-seed-1", "favourite mug is blue", "favourite mug", "blue", now, now),
    )
    con.execute(
        "INSERT OR REPLACE INTO episodic_memories (id, kind, content, created_at) VALUES (?,?,?,?)",
        ("p6c-seed-2", "note", "installed the old version for the p6c test", now),
    )
    con.commit()
    con.close()
    print("seeded")
    sys.exit(0)

con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name NOT LIKE '%fts%' ORDER BY name")]
counts = {t: con.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0] for t in tables}
seed = con.execute("SELECT content FROM memories WHERE id='p6c-seed-1'").fetchone()
seed2 = con.execute("SELECT content FROM episodic_memories WHERE id='p6c-seed-2'").fetchone()
versions = {}
if "schema_versions" in tables:
    versions = {r[0]: r[1] for r in con.execute("SELECT * FROM schema_versions")}
cols = [r[1] for r in con.execute("PRAGMA table_info(reminders)")] if "reminders" in tables else []
print(json.dumps({
    "integrity": con.execute("PRAGMA integrity_check").fetchone()[0],
    "p6c_seed_found": bool(seed and seed[0] == "favourite mug is blue" and seed2),
    "memories": counts.get("memories"),
    "episodic_memories": counts.get("episodic_memories"),
    "audit_log": counts.get("audit_log"),
    "tables": len(tables),
    "schema_versions": versions,
    "reminders_has_retry_anchor": "retry_anchor" in cols,
}))
