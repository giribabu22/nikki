"""Regression tests for P6-R4 lazy local API import guard."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_start_local_api_skips_fastapi_import_when_disabled():
    code = (
        "import os, sys\n"
        "os.environ['NIKKI_LOCAL_API'] = 'false'\n"
        "from nikki import main as m\n"
        "assert m._start_local_api() is None\n"
        "assert 'nikki.api.app' not in sys.modules\n"
        "assert 'fastapi' not in sys.modules\n"
        "from nikki.ui import bubble as b\n"
        "assert b.start_local_api() is None\n"
        "assert 'nikki.api.app' not in sys.modules\n"
        "assert 'fastapi' not in sys.modules\n"
        "print('OK')\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.strip().endswith("OK")
