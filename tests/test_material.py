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
