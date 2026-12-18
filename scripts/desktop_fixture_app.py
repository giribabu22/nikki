"""Disposable Windows GUI used by the direct-desktop live evaluator.

This process never touches user files other than its evaluator-owned JSON state
file.  It intentionally exposes native controls plus custom canvas/label
targets so UIA and coordinate fallbacks can be measured against the same app.
"""
from __future__ import annotations

import argparse
import json
import os
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import ttk


def _atomic_write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, raw_tmp = tempfile.mkstemp(prefix=path.name, suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, sort_keys=True)
        os.replace(raw_tmp, path)
    finally:
        try:
            os.unlink(raw_tmp)
        except FileNotFoundError:
            pass


def run(scenario: str, state_path: Path, title: str) -> None:
    root = tk.Tk()
    root.title(title)
    root.geometry("560x430+160+120")
    root.attributes("-topmost", True)

    state = {
        "scenario": scenario,
        "ready": False,
        "events": [],
        "text": "",
        "checked": False,
        "selected": "Alpha",
    }

    def save(event: str | None = None, **updates) -> None:
        if event:
            state["events"].append(event)
        state.update(updates)
        _atomic_write(state_path, state)

    outer = ttk.Frame(root, padding=14)
    outer.pack(fill="both", expand=True)
    ttk.Label(outer, text="Nikki Desktop Control Fixture", font=("Segoe UI", 14, "bold")).pack(anchor="w")
    ttk.Label(outer, text=scenario, name="scenario_label").pack(anchor="w", pady=(0, 10))

    row = ttk.Frame(outer)
    row.pack(fill="x", pady=4)
    click = ttk.Button(row, text="ClickTarget", name="click_target", command=lambda: save("click"))
    click.pack(side="left", padx=(0, 8))

    visual = tk.Label(row, text="VisualTarget", name="visual_target", bg="#d7ecff", padx=18, pady=8)
    visual.pack(side="left", padx=8)
    visual.bind("<Double-Button-1>", lambda _e: save("double_click"))
    visual.bind("<Button-3>", lambda _e: save("right_click"))

    entry_var = tk.StringVar()
    entry = ttk.Entry(outer, textvariable=entry_var, name="text_target")
    entry.pack(fill="x", pady=6)
    entry_var.trace_add("write", lambda *_: save("text_changed", text=entry_var.get()))
    entry.bind("<Return>", lambda _e: save("enter", text=entry_var.get()))
    entry.bind("<Control-a>", lambda _e: save("hotkey_ctrl_a"))

    choice_row = ttk.Frame(outer)
    choice_row.pack(fill="x", pady=4)
    checked = tk.BooleanVar(value=False)
    check = ttk.Checkbutton(
        choice_row,
        text="EnableFeature",
        name="enable_feature",
        variable=checked,
        command=lambda: save("toggle", checked=bool(checked.get())),
    )
    check.pack(side="left")
    selected = tk.StringVar(value="Alpha")
    combo = ttk.Combobox(
        choice_row,
        name="mode_selector",
        textvariable=selected,
        values=("Alpha", "Beta", "Gamma"),
        state="readonly",
        width=18,
    )
    combo.pack(side="left", padx=18)
    combo.bind("<<ComboboxSelected>>", lambda _e: save("select", selected=selected.get()))

    body = ttk.Frame(outer)
    body.pack(fill="both", expand=True, pady=6)
    listing = tk.Listbox(body, name="scroll_target", height=7)
    for idx in range(60):
        listing.insert("end", f"List item {idx:02d}")
    listing.pack(side="left", fill="both", expand=True)
    listing.bind("<MouseWheel>", lambda _e: save("scroll"))

    canvas = tk.Canvas(body, name="drag_target", width=210, height=150, bg="#f4f4f4", highlightthickness=1)
    canvas.pack(side="left", fill="both", expand=True, padx=(10, 0))
    canvas.create_text(105, 22, text="DragTarget")
    canvas.create_rectangle(45, 58, 95, 108, fill="#6aa9ff", tags=("drag_box",))
    drag_start = {"xy": None}
    canvas.bind("<Button-1>", lambda e: drag_start.__setitem__("xy", (e.x, e.y)))
    canvas.bind(
        "<ButtonRelease-1>",
        lambda e: save("drag", drag_from=drag_start["xy"], drag_to=(e.x, e.y)),
    )

    buttons = ttk.Frame(outer)
    buttons.pack(fill="x", pady=(6, 0))

    def open_dialog() -> None:
        dialog = tk.Toplevel(root, name="result_dialog")
        dialog.title("Fixture Dialog")
        dialog.geometry("280x130+260+220")
        dialog.attributes("-topmost", True)
        ttk.Label(dialog, text="DialogOpened", name="dialog_opened").pack(pady=15)
        ttk.Button(dialog, text="DialogOK", command=dialog.destroy).pack()
        save("dialog_opened")

    ttk.Button(buttons, text="OpenDialog", name="open_dialog", command=open_dialog).pack(side="left")
    ttk.Button(buttons, text="MoveWindow", name="move_window", command=lambda: (root.geometry("560x430+420+180"), save("window_moved"))).pack(side="left", padx=8)

    menu = tk.Menu(root)
    actions = tk.Menu(menu, tearoff=False)
    actions.add_command(label="MenuTarget", command=lambda: save("menu"))
    menu.add_cascade(label="Actions", menu=actions)
    root.config(menu=menu)

    if scenario == "ambiguous_duplicate_labels":
        ttk.Button(buttons, text="DuplicateTarget", command=lambda: save("duplicate_1")).pack(side="left", padx=4)
        ttk.Button(buttons, text="DuplicateTarget", command=lambda: save("duplicate_2")).pack(side="left", padx=4)
    if scenario == "target_disappears_before_click":
        root.after(1400, lambda: (click.destroy(), save("target_disappeared")))
    if scenario == "window_moves_before_click":
        root.after(1400, lambda: (root.geometry("560x430+430+210"), save("window_moved")))

    root.update_idletasks()
    save("ready", ready=True)
    root.after(30000, root.destroy)
    root.mainloop()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--title", required=True)
    args = parser.parse_args()
    run(args.scenario, args.state, args.title)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
