"""main.py's venv hand-over must not import torch (a ~2.5 s main-thread cost)."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_venv_probe_does_not_import_torch():
    code = (
        "import sys, runpy\n"
        "sys.modules['nikki.ai.local_brain'] = None\n"  # stop before the heavy imports
        "src = open('main.py', encoding='utf-8').read().split('_reexec_venv_if_needed()\\n\\n')[0]\n"
        "ns = {'__name__': 'probe', '__file__': __import__('os').path.abspath('main.py')}\n"
        "exec(compile(src, 'main.py', 'exec'), ns)\n"
        "ns['_reexec_venv_if_needed']()\n"
        "print('torch' in sys.modules)\n"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert out.stdout.strip().endswith("False"), out.stdout + out.stderr
