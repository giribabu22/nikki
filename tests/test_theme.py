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
