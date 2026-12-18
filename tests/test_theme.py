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
