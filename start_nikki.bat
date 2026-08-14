@echo off
rem ============================================================
rem  Start Nikki (floating desktop pet).
rem
rem  Uses the project virtualenv's Python (the only interpreter that
rem  has the pinned dependencies installed). pythonw is used so no
rem  console window lingers on the desktop; swap "pythonw" for
rem  "python" on the start line to watch Nikki's log output instead.
rem ============================================================
rem  Run from this script's own directory, so the file is relocatable.
cd /d "%~dp0"

if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" main.py
) else (
    start "" python main.py
)
