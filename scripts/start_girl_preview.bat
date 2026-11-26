@echo off
echo Starting Nikki Anime Girl Desktop Companion...
cd /d "%~dp0.."
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" scripts\nikki_girl_preview.py
) else (
    python scripts\nikki_girl_preview.py
)
pause
