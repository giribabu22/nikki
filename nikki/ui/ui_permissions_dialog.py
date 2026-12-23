"""Windows OS Permission & Consent Dialog for Nikki.

Presents an explicit, transparent permissions consent screen asking the user
for Windows OS access: controlling windows, accessing browser tabs, personal info,
microphone, camera, and screen analysis.
"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from nikki.core import permissions
from nikki.ui import theme, ui_logo, ui_polish


class WindowsPermissionsDialog(QDialog):
    """First-run or on-demand Windows OS permissions prompt."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("What Nikki Can Access")
        self.setWindowIcon(ui_logo.app_icon())
        self.resize(540, 560)
        self.setMinimumSize(480, 480)
        self.setModal(True)

        self._checkboxes: dict[str, QCheckBox] = {}
        self._setup_ui()

    def _setup_ui(self) -> None:
        pal = theme.current()
        self.setStyleSheet(
            f"QDialog {{ background-color: {pal.surface_alt}; color: {pal.text}; font-family: 'Segoe UI', sans-serif; }}"
            f"QPushButton {{ background-color: {pal.control}; color: {pal.text}; border: 1px solid {pal.border}; border-radius: 6px; padding: 7px 16px; font-weight: 500; }}"
            f"QPushButton:hover {{ background-color: {pal.control_hover}; border-color: {pal.accent}; }}"
            f"QPushButton:pressed {{ background-color: {pal.accent}; color: {pal.on_accent}; }}"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)

        header = QVBoxLayout()
        header.setSpacing(4)
        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        title_row.addWidget(ui_logo.LogoBadge(32))
        title = QLabel("What Nikki Can Access")
        title.setStyleSheet(f"font-size: 18px; font-weight: bold; color: {pal.nikki};")
        title_row.addWidget(title, 1)
        header.addLayout(title_row)

        subtitle = QLabel(
            "Switch on what Nikki may use. Anything switched off, she won't touch. "
            "You can change this any time in the Nikki Hub, Settings tab."
        )
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet(f"color: {pal.text_muted}; font-size: 12px; line-height: 1.4;")
        header.addWidget(subtitle)
        root.addLayout(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(10)

        current_perms = permissions.get_all_permissions()

        for key, meta in permissions.PERMISSION_METADATA.items():
            card = QFrame()
            card.setStyleSheet(
                f"QFrame {{ background-color: {pal.surface}; border: 1px solid {pal.border}; border-radius: 8px; padding: 10px; }}"
            )
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(8, 6, 8, 6)
            card_layout.setSpacing(4)

            top_row = QHBoxLayout()
            top_row.setSpacing(8)

            chk = QCheckBox(f"{meta['icon']}  {meta['title']}")
            chk.setStyleSheet(f"font-weight: bold; font-size: 13px; color: {pal.text};")
            chk.setChecked(current_perms.get(key, False))
            self._checkboxes[key] = chk
            top_row.addWidget(chk, 1)

            cat_badge = QLabel(meta["category"])
            cat_badge.setStyleSheet(
                f"background: {pal.control}; color: {pal.text_muted}; font-size: 10px; padding: 2px 6px; border-radius: 4px;"
            )
            top_row.addWidget(cat_badge)
            card_layout.addLayout(top_row)

            desc = QLabel(meta["description"])
            desc.setWordWrap(True)
            desc.setStyleSheet(f"color: {pal.text_muted}; font-size: 11px; margin-left: 24px;")
            card_layout.addWidget(desc)

            content_layout.addWidget(card)

        content_layout.addStretch()
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        btn_bar = QHBoxLayout()
        btn_bar.setSpacing(10)

        select_all_btn = QPushButton("Allow all")
        select_all_btn.clicked.connect(self._select_all)
        btn_bar.addWidget(select_all_btn)

        btn_bar.addStretch()

        deny_all_btn = QPushButton("Essentials only")
        deny_all_btn.setToolTip(
            "Switches on only "
            + ", ".join(permissions.PERMISSION_METADATA[k]["title"].lower()
                        for k in permissions.PERMISSION_METADATA if k in permissions.ESSENTIAL_PERMISSIONS)
            + ". Everything else is switched off"
        )
        deny_all_btn.clicked.connect(self._deny_optional)
        btn_bar.addWidget(deny_all_btn)

        confirm_btn = QPushButton("Save")
        confirm_btn.setStyleSheet(
            f"QPushButton {{ background-color: {pal.accent}; color: {pal.on_accent}; font-weight: bold; padding: 8px 18px; border-radius: 6px; }}"
            f"QPushButton:hover {{ background-color: {pal.accent_hover}; }}"
        )
        confirm_btn.clicked.connect(self._on_confirm)
        btn_bar.addWidget(confirm_btn)

        root.addLayout(btn_bar)
        ui_polish.polish(self)

    def _select_all(self) -> None:
        for chk in self._checkboxes.values():
            chk.setChecked(True)

    def _deny_optional(self) -> None:
        for key, chk in self._checkboxes.items():
            chk.setChecked(key in permissions.ESSENTIAL_PERMISSIONS)

    def _on_confirm(self) -> None:
        res = {key: chk.isChecked() for key, chk in self._checkboxes.items()}
        try:
            permissions.save_permissions(res)
        except OSError as exc:
            QMessageBox.warning(
                self,
                "Couldn't save permissions",
                f"Nikki could not save your permission settings ({type(exc).__name__}). "
                "Existing saved permissions were kept; any turn-offs remain active for this session.",
            )
            return
        self.accept()


def prompt_permissions_if_needed(parent=None) -> bool:
    """Show the Windows OS permissions dialog if the user hasn't been prompted yet."""
    if not permissions.has_been_prompted():
        dlg = WindowsPermissionsDialog(parent=parent)
        return dlg.exec() == QDialog.Accepted
    return True
