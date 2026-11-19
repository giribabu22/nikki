"""Render a 3D avatar scene to PNG files, for checking a pose by eye.

Opens the model's desktop scene in a small window placed off-screen (never
the Nikki app itself), sets the requested action and properties, waits for
the clip to settle and saves a screenshot per action.

Run:  python scripts/render_avatar.py michelle idle sit sit_sleep --out <dir> [--facing -1] [--wait 2.5]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtCore import QTimer, QUrl, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQuick import QQuickView  # noqa: E402

from nikki.avatar import avatar_3d  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("actions", nargs="+")
    ap.add_argument("--out", required=True)
    ap.add_argument("--facing", type=int, default=1)
    ap.add_argument("--wait", type=float, default=2.5)
    ap.add_argument("--size", default="340x440")
    ap.add_argument("--compact", action="store_true", help="the pet's tight framing")
    ap.add_argument("--prop", action="append", default=[], metavar="NAME=VALUE", help="set a scene property (numbers and true/false are converted), e.g. compactCenterY=0.9")
    ap.add_argument("--scene", help="a scene .qml to load instead of the model's desktop scene (e.g. one on the unblended source model)")
    args = ap.parse_args()

    app = QGuiApplication(sys.argv)
    model = avatar_3d.canonical_model(args.model)
    view = QQuickView()
    view.setFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
    view.setColor(Qt.white)
    w, h = (int(v) for v in args.size.split("x"))
    view.resize(w, h)
    view.setResizeMode(QQuickView.SizeRootObjectToView)
    view.setSource(QUrl.fromLocalFile(str(Path(args.scene).resolve() if args.scene else avatar_3d._SCENES[model])))
    if view.status() == QQuickView.Error:
        print([e.toString() for e in view.errors()])
        return 1
    # Place on-screen with opacity 0.0: Windows DWM culls render passes for
    # windows off-screen (e.g. -4000, -4000), which broke subsequent batch renders.
    view.setPosition(100, 100)
    view.setOpacity(0.0)
    view.show()
    root = view.rootObject()
    root.setProperty("facing", args.facing)
    root.setProperty("compact", args.compact)
    for item in args.prop:
        name, _, raw = item.partition("=")
        value = {"true": True, "false": False}.get(raw.lower())
        if value is None:
            try:
                value = float(raw)
            except ValueError:
                value = raw
        root.setProperty(name, value)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    queue = list(args.actions)

    def next_action():
        if not queue:
            app.quit()
            return
        action = queue.pop(0)
        root.setProperty("action", action)

        def shoot():
            path = out / f"{model}_{action}_f{args.facing}.png"
            view.grabWindow().save(str(path))
            print(path)
            next_action()

        QTimer.singleShot(int(args.wait * 1000), shoot)

    QTimer.singleShot(500, next_action)
    app.exec()
    return 0


if __name__ == "__main__":
    sys.exit(main())
