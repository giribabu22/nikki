@echo off
echo Starting Nikki 3D Live Preview...
cd /d "%~dp0.."
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" scripts\preview_3d.py
) else (
    python scripts\preview_3d.py
)
pause
