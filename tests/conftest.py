"""Suite-wide isolation from the real data/ directory.

Every store (history, needs, user controls, habits, reminders, ...) binds
its file path from nikki.core.config.DATA_DIR at import time, so the
override has to be in the environment before any nikki module is imported
-- which is why this lives at conftest import time rather than in a
fixture. Without it, tests that drive commands.handle() or construct the
real stores append test phrases to the user's history and overwrite their
saved preferences.
"""
import atexit
import os
import shutil
import tempfile

_TEST_DATA_DIR = tempfile.mkdtemp(prefix="nikki-test-data-")
os.environ["NIKKI_DATA_DIR"] = _TEST_DATA_DIR
atexit.register(shutil.rmtree, _TEST_DATA_DIR, ignore_errors=True)
