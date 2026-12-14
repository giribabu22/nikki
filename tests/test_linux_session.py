from __future__ import annotations

import pytest

from nikki import main as nikki_main


@pytest.mark.parametrize(
    "env, platform, expected",
    [
        ({"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"}, "linux", "xcb"),
        ({"XDG_SESSION_TYPE": "wayland", "DISPLAY": ":0"}, "linux", "xcb"),
        ({"WAYLAND_DISPLAY": "wayland-0"}, "linux", None),
        ({"XDG_SESSION_TYPE": "x11", "DISPLAY": ":0"}, "linux", None),
        ({"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0", "QT_QPA_PLATFORM": "wayland"}, "linux", "wayland"),
        ({"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"}, "darwin", None),
        ({"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"}, "win32", None),
    ],
)
def test_linux_wayland_desktops_run_nikki_through_x11(env, platform, expected):
    env = dict(env)
    nikki_main._prefer_xwayland(env, platform)
    assert env.get("QT_QPA_PLATFORM") == expected
