import sys

if sys.platform.startswith("linux"):
    sys.modules.setdefault("mouseinfo", None)
