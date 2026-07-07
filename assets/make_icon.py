"""
make_icon.py -- generate assets/accident-report.ico

The ubiquitous first-aid mark: a white rounded tile with a bold red cross
(plus sign) centered on it. Multi-resolution .ico (16/32/48/64/128/256) so it
looks crisp everywhere Windows shows it -- desktop shortcut, taskbar, Alt-Tab.

Run:  py -3 assets/make_icon.py
Needs Pillow (pip install pillow). Regenerate only when the art changes; the
committed accident-report.ico is what setup uses.
"""

from pathlib import Path

from PIL import Image, ImageDraw

# Colors (ASCII-only, no fancy names): white tile, subtle gray edge, medical red.
WHITE = (255, 255, 255, 255)
EDGE = (208, 208, 208, 255)
RED = (211, 47, 47, 255)          # material "red 700" -- reads as first-aid red

SIZES = [16, 32, 48, 64, 128, 256]


def _rounded(draw, box, radius, fill, outline=None, width=1):
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def render(size: int) -> Image.Image:
    # Supersample x4 then downscale so edges/corners are smooth at every size.
    s = size * 4
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    pad = int(s * 0.06)
    tile = [pad, pad, s - pad - 1, s - pad - 1]
    radius = int(s * 0.18)
    edge_w = max(1, int(s * 0.02))
    _rounded(d, tile, radius, fill=WHITE, outline=EDGE, width=edge_w)

    # Red plus sign: two overlapping rounded bars, centered.
    cx = cy = s / 2
    arm = s * 0.62          # full length of each bar
    thick = s * 0.20        # bar thickness
    bar_r = int(thick * 0.28)

    h_bar = [cx - arm / 2, cy - thick / 2, cx + arm / 2, cy + thick / 2]
    v_bar = [cx - thick / 2, cy - arm / 2, cx + thick / 2, cy + arm / 2]
    _rounded(d, h_bar, bar_r, fill=RED)
    _rounded(d, v_bar, bar_r, fill=RED)

    return img.resize((size, size), Image.LANCZOS)


def main():
    out = Path(__file__).with_name("accident-report.ico")
    frames = [render(n) for n in SIZES]
    frames[0].save(out, format="ICO", sizes=[(n, n) for n in SIZES])
    print(f"[OK] wrote {out} ({', '.join(f'{n}x{n}' for n in SIZES)})")


if __name__ == "__main__":
    main()
