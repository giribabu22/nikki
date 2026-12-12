from __future__ import annotations

from PySide6.QtWidgets import QApplication

from nikki.ui import ui_splash, ui_toast


def _app():
    return QApplication.instance() or QApplication([])


def _clear():
    for toast in list(ui_toast._shown):
        toast.close()


def test_toasts_stack_from_the_bottom_and_close_on_dismiss():
    _app()
    _clear()
    first = ui_toast.show("Nikki is ready", "Click her to talk.", "check", "green", ms=0)
    second = ui_toast.show("Nikki is in basic mode", "", "brain", "orange", ms=0)
    assert ui_toast._shown == [first, second]
    assert first.y() < second.y()
    assert first.text.text() == "Click her to talk." and second.text.isHidden()
    second.close()
    assert ui_toast._shown == [first]
    _clear()


def test_post_waits_for_install_and_then_reaches_the_qt_thread():
    app = _app()
    _clear()
    poster = ui_toast._poster
    ui_toast._poster = None
    try:
        assert ui_toast.post("dropped") is False
        ui_toast.install()
        assert ui_toast.post("Nikki is in basic mode", "Connect a brain.", "brain", "orange", 0) is True
        app.processEvents()
        assert [t.title.text() for t in ui_toast._shown] == ["Nikki is in basic mode"]
    finally:
        _clear()
        ui_toast._poster = poster or ui_toast._poster


def test_busy_toast_stays_until_dismissed():
    _app()
    _clear()
    note = ui_toast.busy("Opening Nikki Hub…")
    assert note is not None and not note._timer.isActive()
    note.dismiss()
    assert note._closing
    _clear()


def test_splash_reports_each_step_and_steps_are_safe_without_it():
    _app()
    ui_splash._current = None
    ui_splash.step("nothing to show", 50)
    ui_splash.finish()
    splash = ui_splash.start("Starting…")
    ui_splash.step("Loading voice and speech…", 45)
    assert splash.status.text() == "Loading voice and speech…"
    assert ui_splash.current() is splash
    ui_splash.finish()
    assert ui_splash.current() is None and splash.bar.value() == 100
    splash.close()
