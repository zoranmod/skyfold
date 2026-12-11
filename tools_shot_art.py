"""Paint the made-up photos for tools_screenshots: 48 landscape paintings, IMG_2001.png to IMG_2048.png.

    python tools_shot_art.py <out_dir>

tools_screenshots paints them itself when SKYFOLD_SHOT_ART isn't set, so the Photos window and the
deletion question show pictures instead of flat colour tiles. Nobody's real photos: skies, suns,
hills and lakes from a fixed seed, so every run paints the same 48. These colours are the paintings'
own, not the app's (the app's come from skyfold/ui/sky-tokens.json).
"""
import math
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

COUNT = 48
W, H = 900, 900
SKIES = [((250, 180, 120), (120, 150, 210)), ((255, 140, 110), (70, 60, 130)), ((170, 210, 240), (60, 120, 200)),
         ((255, 210, 150), (230, 120, 120)), ((200, 230, 250), (120, 170, 220)), ((40, 50, 100), (120, 90, 160)),
         ((255, 230, 190), (150, 200, 230)), ((250, 160, 170), (110, 100, 170))]
LANDS = [[(70, 110, 90), (40, 80, 70), (25, 55, 50)], [(120, 90, 130), (80, 60, 100), (40, 35, 70)],
         [(140, 160, 90), (90, 120, 70), (50, 80, 50)], [(170, 120, 90), (120, 80, 70), (70, 50, 50)],
         [(90, 130, 160), (60, 95, 130), (35, 60, 90)], [(150, 150, 120), (100, 110, 90), (60, 70, 60)]]


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def paint(out: Path) -> list[Path]:
    """Paint the 48 pictures into out (made if missing) and return their paths."""
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for n in range(COUNT):
        rnd = random.Random(n * 7919)
        top, bottom = rnd.choice(SKIES)
        if rnd.random() < 0.5:
            top, bottom = bottom, top
        im = Image.new("RGB", (W, H))
        d = ImageDraw.Draw(im)
        for y in range(H):
            d.line([(0, y), (W, y)], fill=lerp(bottom, top, y / H))
        sx, sy, sr = rnd.randint(150, 750), rnd.randint(150, 420), rnd.randint(50, 110)
        glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(glow).ellipse((sx - sr * 2, sy - sr * 2, sx + sr * 2, sy + sr * 2), fill=(255, 240, 210, 90))
        im.paste(glow.filter(ImageFilter.GaussianBlur(60)), (0, 0), glow.filter(ImageFilter.GaussianBlur(60)))
        d.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=(255, 244, 220))
        land = rnd.choice(LANDS)
        for layer, colour in enumerate(land):
            base = 430 + layer * 130 + rnd.randint(-40, 40)
            amp, freq, phase = rnd.randint(40, 120), rnd.uniform(0.004, 0.012), rnd.uniform(0, 6.3)
            pts = [(x, base - amp * (0.6 * math.sin(x * freq + phase) + 0.4 * math.sin(x * freq * 2.7 + phase * 2)))
                   for x in range(0, W + 10, 10)]
            d.polygon(pts + [(W, H), (0, H)], fill=colour)
        if rnd.random() < 0.4:  # a lake reflecting the sky
            wy = rnd.randint(720, 800)
            for y in range(wy, H):
                d.line([(0, y), (W, y)], fill=lerp(top, bottom, (y - wy) / (H - wy) * 0.5))
        im = im.filter(ImageFilter.GaussianBlur(1.2))
        paths.append(out / f"IMG_{2001 + n}.png")
        im.save(paths[-1])
    return paths


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    print(f"{len(paint(Path(sys.argv[1])))} paintings in {sys.argv[1]}")
