import pytest

from nikki.ui import theme

PAIRS = [
    ("text", "surface"), ("text_muted", "surface"), ("text", "surface_alt"),
    ("text_muted", "surface_alt"), ("on_accent", "accent"),
    ("on_accent", "accent_hover"), ("on_accent", "accent_pressed"),
    ("user", "user_bg"), ("nikki", "nikki_bg"),
    ("text", "user_bg"), ("text", "nikki_bg"), ("text", "control"),
]


@pytest.mark.parametrize("palette", [theme.LIGHT, theme.DARK], ids=["light", "dark"])
@pytest.mark.parametrize("fg,bg", PAIRS)
def test_every_text_pair_meets_wcag_aa(palette, fg, bg):
    ratio = theme.contrast(getattr(palette, fg), getattr(palette, bg))
    assert ratio >= 4.5, f"{fg} on {bg} is {ratio:.2f}:1"


def test_contrast_known_values():
    assert theme.contrast("#000000", "#ffffff") == pytest.approx(21.0)
    assert theme.contrast("#777777", "#777777") == pytest.approx(1.0)


def test_env_override(monkeypatch):
    monkeypatch.setenv("NIKKI_THEME", "dark")
    assert theme.current() is theme.DARK
    monkeypatch.setenv("NIKKI_THEME", "light")
    assert theme.current() is theme.LIGHT


def test_light_is_the_default_and_system_follows_windows(monkeypatch):
    monkeypatch.delenv("NIKKI_THEME", raising=False)
    assert theme.system_is_dark() is False
    monkeypatch.setenv("NIKKI_THEME", "system")
    monkeypatch.setattr(theme, "_windows_prefers_dark", lambda: True)
    from PySide6.QtGui import QGuiApplication

    if QGuiApplication.instance() is None:
        assert theme.system_is_dark() is True


@pytest.mark.parametrize("fg,bg", [
    ("on", "bg"), ("on", "con"), ("on", "high"), ("onv", "bg"), ("onv", "con"), ("onv", "high"),
    ("on_primary", "primary"), ("on_pc", "pc"), ("on_sc", "sc"), ("primary", "con"),
    ("green", "green_c"), ("amber", "amber_c"), ("red", "red_c"), ("blue", "blue_c"),
    ("pink", "pink_c"), ("gold", "gold_c"), ("green", "con"), ("red", "con"), ("amber", "con"),
])
def test_light_material_palette_meets_wcag_aa(fg, bg):
    from nikki.ui.ui_material import LIGHT_M

    ratio = theme.contrast(LIGHT_M[fg], LIGHT_M[bg])
    assert ratio >= 4.5, f"{fg} on {bg} is {ratio:.2f}:1"


MATERIAL_PAIRS = [
    ("on_sc", "sc"), ("on_sc", "hover"), ("on_sc", "pressed"),
    ("disabled_fg", "disabled_bg"), ("on_primary", "primary"),
    ("on_primary", "primary_h"), ("on", "highest"), ("on", "con"), ("onv", "con"),
]


@pytest.mark.parametrize("scheme", ["dark", "light"])
@pytest.mark.parametrize("fg,bg", MATERIAL_PAIRS)
def test_material_button_colours_are_readable(scheme, fg, bg):
    from nikki.ui import ui_material

    table = dict(ui_material.M) if scheme == "dark" else {**ui_material.M, **ui_material.LIGHT_M}
    ratio = theme.contrast(table[fg], table[bg])
    assert ratio >= 4.5, f"{scheme}: {fg} on {bg} is {ratio:.2f}:1"


def test_white_on_ok_buttons_is_readable_in_both_themes():
    from nikki.ui import ui_material

    for table in (ui_material.M, ui_material.LIGHT_M):
        for key in ("ok", "ok_h"):
            if key in table:
                assert theme.contrast("#ffffff", table[key]) >= 4.5, key


def test_inputs_are_readable_even_when_windows_is_dark(monkeypatch):
    monkeypatch.setenv("NIKKI_THEME", "light")
    from PySide6.QtWidgets import QApplication, QLineEdit

    app = QApplication.instance() or QApplication([])
    app._nikki_theme_applied = False
    theme.apply_app_theme(app)
    field = QLineEdit()
    field.setText("hello")
    field.resize(200, 30)
    field.show()
    app.processEvents()
    background = field.grab().toImage().pixelColor(10, 15).name()
    assert theme.contrast(theme.LIGHT.text, background) >= 4.5


@pytest.mark.parametrize("field", [f for f in theme.Palette.__dataclass_fields__])
def test_light_palette_is_never_converted_a_second_time(field):
    from nikki.ui import ui_material

    value = getattr(theme.LIGHT, field).lower()
    assert value not in ui_material._COLOR_MAP, f"LIGHT.{field} {value} would be remapped to a dark colour"
    css = f"QFrame {{ background: {value}; color: {value}; }}"
    assert ui_material.remap_css(css) == css
