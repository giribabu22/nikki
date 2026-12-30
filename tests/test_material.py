from __future__ import annotations

from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QFrame, QLabel, QPushButton, QVBoxLayout

from nikki.ui import ui_material as mat


def _app():
    return QApplication.instance() or QApplication([])


def test_colours_map_by_role_background_versus_text():
    css = "background-color: #10b981; color: #10b981; border: 1px solid #334155;"
    out = mat.remap_css(css)
    assert f"background-color: {mat.M['green_c']}" in out
    assert f"color: {mat.M['green']}" in out
    assert mat.M["ov"] in out


def test_remap_is_stable_and_leaves_unknown_colours_alone():
    css = "QPushButton { background: #6366f1; color: #123456; }"
    once = mat.remap_css(css)
    assert mat.remap_css(once) == once
    assert "#123456" in once


def test_buttons_become_pills_sized_to_their_padding():
    _app()
    small = QPushButton("x")
    small.setStyleSheet("QPushButton { background: #1e293b; padding: 4px 10px; border-radius: 4px; }")
    plain = QPushButton("y")
    plain.setStyleSheet("background-color: #6366f1; color: white; font-weight: bold;")
    mat._restyle(small)
    mat._restyle(plain)
    assert "border-radius: 12px" in small.styleSheet()
    assert "border-radius: 18px" in plain.styleSheet()
    assert "font-weight: 600" in plain.styleSheet()
    before = plain.styleSheet()
    mat._restyle(plain)
    assert plain.styleSheet() == before


def test_theme_reaches_widgets_restyled_or_added_later():
    _app()
    dlg = QDialog()
    dlg.setStyleSheet("QDialog { background-color: #0b0f19; }")
    lay = QVBoxLayout(dlg)
    btn = QPushButton("Go")
    lay.addWidget(btn)
    mat.theme(dlg)
    dlg.show()
    assert "#0b0f19" not in dlg.styleSheet() and mat.M["bg"] in dlg.styleSheet()
    btn.setStyleSheet("background-color: #ef4444;")
    assert mat.M["red_c"] in btn.styleSheet()
    late = QFrame()
    late.setStyleSheet("background-color: #1e293b; border-radius: 8px;")
    lay.addWidget(late)
    assert mat.M["high"] in late.styleSheet() and "border-radius: 20px" in late.styleSheet()
    dlg.setStyleSheet("QDialog { background: #0f172a; }")
    assert dlg.styleSheet().endswith(dlg._material_css)
    dlg.deleteLater()


def test_switch_images_and_icon_badges_exist():
    _app()
    css = mat.stylesheet()
    assert "switch_on.png" in css and (mat._asset_dir() / "switch_on@2x.png").exists()
    badge = mat.IconBadge("mic", "green")
    assert badge.text() and badge.width() == 40
    dlg = QDialog()
    QVBoxLayout(dlg).addWidget(QCheckBox("Microphone"))
    mat.theme(dlg)
    dlg.deleteLater()


def test_install_themes_dialogs_but_not_see_through_pet_windows():
    _app()
    from PySide6.QtCore import Qt

    dlg = QDialog()
    QVBoxLayout(dlg).addWidget(QLabel("hi"))
    mat._theme_window(dlg)
    assert dlg.property("_material_themed")
    pet = QDialog()
    pet.setAttribute(Qt.WA_TranslucentBackground)
    mat._theme_window(pet)
    assert not pet.property("_material_themed")


def test_confirmation_dialog_opens():
    _app()
    from nikki.ui.ui_confirmation_dialog import InteractiveConfirmationDialog

    dlg = InteractiveConfirmationDialog("Close Chrome?", "Nikki wants to close 3 windows.", {"tool": "close_window"})
    assert dlg.windowTitle() == "Close Chrome?"
    dlg.deleteLater()


def _wheel_event(widget, delta_y: int = -120):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent

    pos = QPointF(widget.rect().center())
    gpos = QPointF(widget.mapToGlobal(widget.rect().center()))
    return QWheelEvent(
        pos, gpos, QPoint(0, 0), QPoint(0, delta_y),
        Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False,
    )


def test_wheel_scrolls_page_instead_of_closed_combo_or_unfocused_spinbox(monkeypatch):
    from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QScrollArea, QSlider, QSpinBox, QWidget

    app = _app()
    guard1 = mat.install_wheel_guard(app)
    guard2 = mat.install_wheel_guard(app)
    assert guard1 is not None and guard1 is guard2

    # Unthemed dialog with nested scroll area + material_native subtree.
    dlg = QDialog()
    dlg.resize(320, 180)
    outer = QVBoxLayout(dlg)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    body = QWidget()
    body.setProperty("material_native", True)
    body.setMinimumHeight(800)
    lay = QVBoxLayout(body)
    combo = QComboBox()
    combo.addItems(["First", "Second", "Third"])
    combo.setCurrentIndex(1)
    editable_combo = QComboBox()
    editable_combo.setEditable(True)
    editable_combo.addItems(["Alpha", "Beta", "Gamma"])
    editable_combo.setCurrentIndex(1)
    spin = QSpinBox()
    spin.setRange(0, 100)
    spin.setValue(50)
    dspin = QDoubleSpinBox()
    dspin.setRange(0.0, 10.0)
    dspin.setValue(5.0)
    slider = QSlider()
    slider.setRange(0, 100)
    slider.setValue(50)
    lay.addWidget(combo)
    lay.addWidget(editable_combo)
    lay.addWidget(spin)
    lay.addWidget(dspin)
    lay.addWidget(slider)
    lay.addStretch()
    scroll.setWidget(body)
    outer.addWidget(scroll)
    dlg.show()
    app.processEvents()

    # Closed combo (even when focused), editable combo line edit, unfocused spinboxes/slider ignore wheel.
    dlg.activateWindow()
    combo.setFocus()
    app.processEvents()
    ev = _wheel_event(combo, -120)
    QApplication.sendEvent(combo, ev)
    assert combo.currentIndex() == 1
    assert not ev.isAccepted()
    assert scroll.verticalScrollBar().value() > 0

    ev_edit = _wheel_event(editable_combo.lineEdit(), -120)
    QApplication.sendEvent(editable_combo.lineEdit(), ev_edit)
    assert editable_combo.currentIndex() == 1
    assert not ev_edit.isAccepted()

    ev_spin = _wheel_event(spin, -120)
    QApplication.sendEvent(spin, ev_spin)
    assert spin.value() == 50
    assert not ev_spin.isAccepted()

    ev_dspin = _wheel_event(dspin, -120)
    QApplication.sendEvent(dspin, ev_dspin)
    assert dspin.value() == 5.0
    assert not ev_dspin.isAccepted()

    ev_slider = _wheel_event(slider, -120)
    QApplication.sendEvent(slider, ev_slider)
    assert slider.value() == 50
    assert not ev_slider.isAccepted()

    # Open combo popup allows wheel events through (both on combo and popup view).
    with monkeypatch.context() as mp:
        combo.showPopup()
        app.processEvents()
        if not combo.view().isVisible():
            mp.setattr(combo.view(), "isVisible", lambda: True)
        ev_open = _wheel_event(combo, -120)
        QApplication.sendEvent(combo, ev_open)
        assert ev_open.isAccepted()
        ev_view = _wheel_event(combo.view().viewport(), -120)
        QApplication.sendEvent(combo.view().viewport(), ev_view)
        assert not mat._should_block_wheel(combo.view().viewport())
        combo.hidePopup()

    # Focused spinbox allows wheel events through.
    dlg.activateWindow()
    spin.setFocus()
    app.processEvents()
    ev_focused = _wheel_event(spin, 120)
    QApplication.sendEvent(spin, ev_focused)
    assert spin.value() > 50 or ev_focused.isAccepted()

    # Verify material_native container inside themed window is still protected.
    combo.setCurrentIndex(1)
    scroll.verticalScrollBar().setValue(0)
    mat.theme(dlg)
    ev_themed = _wheel_event(combo, -120)
    QApplication.sendEvent(combo, ev_themed)
    assert combo.currentIndex() == 1
    assert not ev_themed.isAccepted()
    assert scroll.verticalScrollBar().value() > 0

    dlg.close()
    dlg.deleteLater()
