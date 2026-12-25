"""Launcher. The real entry point is nikki/main.py (also installed as the
`nikki` console script); this file stays at the repo root because the
PyInstaller specs, scripts/build_package.py, start_nikki.bat and
`python main.py` all start from here.

It adds the hand-over to the project's .venv, which has to be relative to
the repo root (nikki/main.py would look in nikki/.venv), and starts the
crash watcher (nikki/core/supervisor.py) before nikki.main imports Qt.
"""
from __future__ import annotations

import os
import sys

def _reexec_venv_if_needed() -> None:
    """Hand over to the project's .venv when started with another Python.
    Compares paths only: the old check imported torch here, which cost ~2.5 s
    on the main thread before any window could appear."""
    if getattr(sys, "frozen", False):
        return
    base_dir = os.path.dirname(os.path.abspath(__file__))
    venv_dir = os.path.join(base_dir, ".venv")
    venv_py = os.path.join(venv_dir, "Scripts", "python.exe")
    if not os.path.isfile(venv_py) or os.path.normcase(os.path.abspath(sys.prefix)) == os.path.normcase(venv_dir):
        return
    import subprocess
    sys.exit(subprocess.call([venv_py] + sys.argv))

_reexec_venv_if_needed()


def _supervise_if_wanted() -> None:
    if any(flag in sys.argv for flag in ("--bootstrap", "--local-brain-server", "--mcp-server", "-m", "-c",
                                         "--multiprocessing-fork", "--self-check", "--rollback-update")):
        return
    from nikki.core import supervisor

    if supervisor.wanted():
        sys.exit(supervisor.run())


if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()
    _supervise_if_wanted()

from nikki.main import main

if __name__ == "__main__":
    main()
