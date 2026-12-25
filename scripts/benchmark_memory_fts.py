"""Run with python -m scripts.benchmark_memory_fts from the repository root.

Only synthetic data in temporary directories. Run each size independently.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import sqlite3
import statistics
import tempfile
import time
import tracemalloc
from pathlib import Path
from types import SimpleNamespace


def elapsed_ms(fn):
    start = time.perf_counter_ns()
    fn()
    return (time.perf_counter_ns() - start) / 1e6


def measure(state, repeats):
    from nikki.mind import recall

    def lookup(query):
        result = recall.recall(state, query, now=1_800_000_000, stores=("fact",))
        assert result, query
        return result

    metrics = {}
    for label, query in (("selective", "zanzibar deployment"), ("broad", "project")):
        first = lookup(query)
        if label == "selective":
            assert "zanzibar" in first[0].text
        times = [elapsed_ms(lambda: lookup(query)) for _ in range(repeats)]
        metrics[label + "_avg_ms"] = statistics.mean(times)
        metrics[label + "_median_ms"] = statistics.median(times)
    tracemalloc.start()
    lookup("zanzibar deployment")
    metrics["peak_python_kib"] = tracemalloc.get_traced_memory()[1] / 1024
    tracemalloc.stop()
    return metrics


def benchmark(path, size, repeats):
    from nikki.ai.semantic_memory import SemanticMemoryStore
    from nikki.core import memory_fts
    from nikki.core.db import Database

    db = Database(path / "synthetic.db")
    try:
        memory_fts.disable(db)
        state = SimpleNamespace(db=db, semantic_memory=SemanticMemoryStore(path / "facts.json", db=db))
        with db.transaction() as conn:
            conn.executemany(
                "INSERT INTO memories(id, predicate, value, content, created_at, updated_at, slot) "
                "VALUES (?, 'note', ?, ?, ?, ?, 'note')",
                (
                    (str(i), value, f"user note {value}", 1_800_000_000 - i, 1_800_000_000 - i)
                    for i in range(size)
                    for value in [f"project {i} " + ("zanzibar deployment" if i % 1000 == 0 else "daily review")]
                ),
            )
        db.execute("VACUUM")
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        before = db.path.stat().st_size

        def update(iteration):
            label = "daily review" if iteration % 2 else "weekly review"
            with memory_fts.memory_transaction(db) as conn:
                conn.executemany(
                    "UPDATE memories SET value = ?, content = ? WHERE id = ?",
                    ((f"project {i} {label}", f"user note project {i} {label}", str(i))
                     for i in range(1, 100)),
                )

        plain = measure(state, repeats)
        plain["update_99_ms"] = statistics.mean(elapsed_ms(lambda: update(i)) for i in range(repeats))
        build = elapsed_ms(lambda: memory_fts.rebuild(db))
        # Use a fresh runtime state as on a normal open after migrating.
        db.close()
        db = Database(path / "synthetic.db")
        assert memory_fts.ensure(db)
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        after = db.path.stat().st_size
        state = SimpleNamespace(db=db, semantic_memory=SemanticMemoryStore(path / "facts.json", db=db))
        indexed = measure(state, repeats)
        indexed["update_99_ms"] = statistics.mean(elapsed_ms(lambda: update(i + repeats)) for i in range(repeats))
        assert memory_fts.healthy(db) and memory_fts.sync(db) == 0
        return {"rows": size, "plain": plain, "fts": indexed, "build_ms": build,
                "db_bytes": before, "added_bytes": after - before}
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", default=[100, 1000, 10000, 50000])
    parser.add_argument("--repeats", type=int, default=6)
    args = parser.parse_args()
    if min(args.sizes) < 100 or args.repeats < 1:
        parser.error("use sizes >= 100 and at least one repeat")
    print(platform.platform(), platform.python_version(), sqlite3.sqlite_version, args.repeats, flush=True)
    with tempfile.TemporaryDirectory() as root:
        os.environ.update(NIKKI_DATA_DIR=root, NIKKI_EMBED_RECALL="false", NIKKI_EMBED_MODEL="off")
        for n in args.sizes:
            with tempfile.TemporaryDirectory(dir=root) as folder:
                print(json.dumps(benchmark(Path(folder), n, args.repeats)), flush=True)


if __name__ == "__main__":
    main()
