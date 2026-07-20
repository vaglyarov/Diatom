#!/usr/bin/env python
# Diatom placeholder icon generator
# ---------------------------------------------------------------------------
# Writes a simple lettered 24x24 tile for every component icon that does NOT
# already exist in assets/icons/. It never overwrites a real (designed) icon,
# so it is safe to run repeatedly and safe to run after you have added some of
# your own artwork. The tiles are only stand-ins so the Diatom ribbon tab looks
# complete while the final icons are being drawn.
#
# Run inside the pytopo3d conda env (Pillow lives there):
#   python tools/make_placeholder_icons.py
#
# See assets/icons/ICON-BRIEF.md for the real-icon spec.

import os

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ICON_DIR = os.path.normpath(os.path.join(HERE, "..", "assets", "icons"))

SIZE = 24
SCALE = 4  # supersample then downscale for smoother edges
BIG = SIZE * SCALE

# (filename stem, short label, panel accent RGB)
SETUP = (0x1F, 0x9E, 0x96)      # teal
MODEL = (0x5B, 0x6C, 0xB8)      # slate blue
SOLVE = (0xE0, 0x8A, 0x1E)      # amber
OUTPUT = (0x8A, 0x5C, 0xC8)     # violet
TAB = (0x2B, 0x2F, 0x38)        # dark neutral

COMPONENTS = [
    ("diatom_domain", "Do", SETUP),
    ("diatom_supports", "Su", SETUP),
    ("diatom_loads", "Lo", SETUP),
    ("diatom_environment", "En", SETUP),
    ("diatom_model", "Mo", MODEL),
    ("diatom_configurator", "Cf", MODEL),
    ("diatom_solver", "So", SOLVE),
    ("diatom_live_preview", "Lp", SOLVE),
    ("diatom_result", "Re", OUTPUT),
    ("diatom_data", "Da", OUTPUT),
    ("diatom_gif", "Gf", OUTPUT),
    ("diatom_tab", "Di", TAB),
]


def _font(px):
    """Best-effort bold font; falls back to PIL's default if none found."""
    candidates = [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/Library/Fonts/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for path in candidates:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, px)
            except Exception:
                pass
    return ImageFont.load_default()


def _rounded_tile(rgb):
    img = Image.new("RGBA", (BIG, BIG), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    m = 1 * SCALE                     # 1px margin at ship size
    r = 5 * SCALE                     # corner radius
    d.rounded_rectangle(
        [m, m, BIG - m - 1, BIG - m - 1],
        radius=r,
        fill=rgb + (255,),
    )
    return img, d


def make(stem, label, rgb):
    img, d = _rounded_tile(rgb)
    font = _font(11 * SCALE)
    # center the 2-char label
    bbox = d.textbbox((0, 0), label, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    d.text(
        ((BIG - tw) / 2 - bbox[0], (BIG - th) / 2 - bbox[1]),
        label,
        font=font,
        fill=(255, 255, 255, 255),
    )
    return img.resize((SIZE, SIZE), Image.LANCZOS)


def main():
    os.makedirs(ICON_DIR, exist_ok=True)
    made, kept = [], []
    for stem, label, rgb in COMPONENTS:
        path = os.path.join(ICON_DIR, stem + ".png")
        if os.path.isfile(path):
            kept.append(stem)
            continue
        make(stem, label, rgb).save(path)
        made.append(stem)

    print("Icon directory:", ICON_DIR)
    if made:
        print("Generated placeholders ({}):".format(len(made)))
        for s in made:
            print("  +", s + ".png")
    if kept:
        print("Kept existing icons ({}): {}".format(len(kept), ", ".join(kept)))
    if not made:
        print("Nothing to generate - all icons already present.")


if __name__ == "__main__":
    main()
