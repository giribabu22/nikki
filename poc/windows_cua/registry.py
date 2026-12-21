"""Windows app identities. Only exact Start menu names and installed binaries are eligible."""
import os
from pathlib import Path

from nikki.automation import app_launcher

from .driver import DriverError

# Display name, alternative Start menu names, known process names.
APPS = {
    "Calculator": ((), ("calculatorapp.exe","calculator.exe","calc.exe")),
    "Notepad": ((), ("notepad.exe",)),
    "Paint": ((), ("mspaint.exe","paintapp.exe")),
    "File Explorer": (("Explorer",), ("explorer.exe",)),
    "Settings": (("Windows Settings",), ("systemsettings.exe",)),
    "Chrome": (("Google Chrome",), ("chrome.exe",)),
    "Edge": (("Microsoft Edge",), ("msedge.exe",)),
    "Photos": (("Microsoft Photos",), ("photos.exe","microsoft.photos.exe")),
    "Snipping Tool": ((), ("snippingtool.exe",)),
    "Task Manager": ((), ("taskmgr.exe",)),
    "Windows Terminal": (("Terminal",), ("windowsterminal.exe","wt.exe")),
    "VS Code": (("Visual Studio Code",), ("code.exe",)),
}


def canonical(name):
    return next((app for app,(aliases,_) in APPS.items()
                 if name.casefold() in {a.casefold() for a in (app,*aliases)}), None)


def launch_params(app):
    aliases, processes = APPS[app]
    index = app_launcher._get_index()
    for alias in (app, *aliases):
        match = index.get(alias.lower())
        if match:
            value = str(match)
            if value.startswith("shell:AppsFolder\\") and "!" in value:
                return {"aumid":value.split("\\",1)[1]}
            if Path(value).is_file() and Path(value).suffix.lower() in (".exe",".lnk"):
                return {"path":value}
            return {"name":alias}
    root = Path(os.environ.get("SystemRoot",r"C:\Windows"))
    for exe in processes:
        path = root / ("explorer.exe" if exe=="explorer.exe" else "System32/"+exe)
        if path.is_file():
            return {"path":str(path)}
    raise DriverError(f"{app} not detected. Check the installation or Start menu registration.")


def inventory():
    for app in APPS:
        try:
            launch_params(app)
            status = "detected"
        except DriverError:
            status = "not detected"
        print(app, status)
