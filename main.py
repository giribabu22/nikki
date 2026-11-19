"""Launcher. The real entry point is nikki/main.py (also installed as the
`nikki` console script); this file stays at the repo root because the
PyInstaller specs, scripts/build_package.py, start_nikki.bat and
`python main.py` all start from here.

All it adds is the hand-over to the project's .venv, which has to be
relative to the repo root (nikki/main.py would look in nikki/.venv).
"""
from __future__ import annotations

import os
import sys

def _reexec_venv_if_needed() -> None:
    """Hand over to the project's .venv when started with another Python.
    Compares paths only: the old check imported torch here, which cost ~2.5 s
    on the main thread before any window could appear."""
    if getattr(sys, "frozen", False):
        return  # a frozen build has no .venv; nikki.main sets up its DLL paths
    base_dir = os.path.dirname(os.path.abspath(__file__))
    venv_dir = os.path.join(base_dir, ".venv")
    venv_py = os.path.join(venv_dir, "Scripts", "python.exe")
    if not os.path.isfile(venv_py) or os.path.normcase(os.path.abspath(sys.prefix)) == os.path.normcase(venv_dir):
        return
    import subprocess
    sys.exit(subprocess.call([venv_py] + sys.argv))

_reexec_venv_if_needed()

from nikki.main import main  # noqa: E402 -- after the venv hand-over, on purpose

if __name__ == "__main__":
    main()
