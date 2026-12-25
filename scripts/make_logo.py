from __future__ import annotations

from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "nikki" / "assets"
LOGO = ASSETS / "logo"
MASTER = LOGO / "nikki-logo-master.png"
SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256, 512)
ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
ICNS_SIZES = (16, 32, 64, 128, 256, 512, 1024)
MAC_INSET = 100 / 1024


def render(master: Image.Image, size: int, inset: float = 0.0) -> Image.Image:
    pad = round(size * inset)
    target = max(1, size - 2 * pad)
    resized = master.resize((target, target), Image.Resampling.LANCZOS)
    if pad == 0:
        return resized
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.paste(resized, (pad, pad), resized)
    return canvas


def main() -> int:
    master = Image.open(MASTER).convert("RGBA")
    for size in SIZES:
        render(master, size).save(LOGO / f"nikki-{size}.png", optimize=True)
    render(master, 256).save(ASSETS / "nikki.png", optimize=True)
    ico = [render(master, size) for size in ICO_SIZES]
    ico[-1].save(ASSETS / "nikki.ico", sizes=[(s, s) for s in ICO_SIZES], append_images=ico[:-1])
    icns = [render(master, size, MAC_INSET) for size in ICNS_SIZES]
    icns[-1].save(ASSETS / "nikki.icns", append_images=icns[:-1])
    print(f"Wrote {len(SIZES)} PNGs to {LOGO}, plus nikki.png, nikki.ico and nikki.icns")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
