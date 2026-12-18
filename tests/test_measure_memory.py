from __future__ import annotations

import importlib.util
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "measure_memory", Path(__file__).resolve().parent.parent / "scripts" / "measure_memory.py"
)
measure_memory = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(measure_memory)


def test_imports_report_flags_the_budget():
    rows = [
        {"module": "a", "mb": 40.0, "seconds": 0.1, "heavy": [], "error": ""},
        {"module": "b", "mb": 300.0, "seconds": 2.0, "heavy": ["cv2"], "error": ""},
    ]
    text = measure_memory.imports_report(rows)
    assert "| b | 300 | 2.0 | cv2 |" in text
    assert "over the 250 MB idle budget" in text


def test_features_report_shows_what_each_feature_adds():
    rows = [{"feature": "voice", "base_mb": 35.0, "mb": 420.0, "error": ""},
            {"feature": "camera", "base_mb": 35.0, "mb": 35.0, "error": "ImportError: cv2"}]
    text = measure_memory.features_report(rows)
    assert "| voice | 385 | 420 |  |" in text
    assert "error: ImportError: cv2" in text


def test_import_probe_runs_in_a_fresh_process():
    row = measure_memory.probe("nikki.core.config")
    assert row["module"] == "nikki.core.config" and not row["error"] and row["mb"] > 0
