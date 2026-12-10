"""Makes the Microsoft Store pictures (1920 x 1080) from tools_screenshots.py's pictures, all of made-up content.

    SKYFOLD_SHOT_SCALE=2 SKYFOLD_SHOT_ART=<folder of made-up IMG_*.png> python tools_screenshots.py <shots>
    python packaging/msix/store-pictures.py <shots> <out folder>

Colours from skyfold/ui/sky-tokens.json (the Dark theme), the logo from site/assets, the text in the
tokens' display font (Segoe UI Variable Display). Nothing here names Apple's products: the pictures
say what Skyfold does, the listing text says what it works with.
"""
import os
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from skyfold.ui.tokens import DARK, TOKENS  # noqa: E402

shots, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
W, H = 1920, 1080


def rgb(hex_colour: str) -> tuple[int, int, int]:
    h = hex_colour.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


FONTS = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"


def font(size: int, weight: int) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(str(FONTS / "SegUIVar.ttf"), size)  # Segoe UI Variable (the tokens' display font)
    try:
        f.set_variation_by_axes([weight, 36])  # (wght, opsz: the Display cut)
    except (OSError, ValueError):
        pass
    return f


H1, BODY, NAME = font(84, 700), font(36, 400), font(40, 600)
BG, TEXT, MUTED, ACCENT = rgb(DARK["bg"]), rgb(DARK["text"]), rgb(DARK["muted"]), rgb(DARK["accent"])
LOGO = Image.open(ROOT / "site" / "assets" / "icon-96.png").convert("RGBA").resize((64, 64), Image.LANCZOS)
RADIUS = 2 * TOKENS["radius"]["window"]  # (the pictures are at 200 %)


def backdrop() -> Image.Image:
    """The Dark theme's window colour, lit by the accent from the right."""
    base = Image.new("RGB", (W, H), BG)
    glow = Image.new("L", (W, H), 0)
    px = glow.load()
    for y in range(0, H, 2):
        for x in range(0, W, 2):
            d = ((x - W * 0.78) ** 2 / (W * 0.55) ** 2 + (y - H * 0.5) ** 2 / (H * 0.75) ** 2) ** 0.5
            v = int(max(0.0, 1.0 - d) * 70)
            px[x, y] = v
            if x + 1 < W:
                px[x + 1, y] = v
            if y + 1 < H:
                px[x, y + 1] = v
                if x + 1 < W:
                    px[x + 1, y + 1] = v
    base.paste(Image.new("RGB", (W, H), ACCENT), (0, 0), glow)
    return base.convert("RGBA")


BASE = backdrop()


def wrap(d: ImageDraw.ImageDraw, text: str, f, width: int) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        t = (cur + " " + word).strip()
        if d.textlength(t, font=f) > width and cur:
            lines.append(cur)
            cur = word
        else:
            cur = t
    return lines + [cur]


def card(pic: Image.Image, box: tuple[int, int]) -> Image.Image:
    """The picture at most box large, with rounded corners (it carries its own wallpaper and shadow)."""
    k = min(box[0] / pic.width, box[1] / pic.height, 1.0)
    p = pic.convert("RGBA").resize((round(pic.width * k), round(pic.height * k)), Image.LANCZOS)
    mask = Image.new("L", p.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, p.width - 1, p.height - 1), RADIUS, fill=255)
    alpha = Image.composite(p.getchannel("A"), Image.new("L", p.size, 0), mask)
    p.putalpha(alpha)
    return p


def make(name: str, title: str, body: str, src: str, box=(1120, 940), title_width: int = 600) -> None:
    im = BASE.copy()
    d = ImageDraw.Draw(im)
    im.alpha_composite(LOGO, (96, 64))
    d.text((176, 72), "Skyfold", font=NAME, fill=TEXT)
    x, y = 96, 360
    for line in wrap(d, title, H1, title_width):
        d.text((x, y), line, font=H1, fill=TEXT)
        y += 100
    y += 30
    for line in wrap(d, body, BODY, 560):
        d.text((x, y), line, font=BODY, fill=MUTED)
        y += 52
    pic = card(Image.open(shots / src), box)
    px, py = 760 + (W - 760 - 64 - pic.width) // 2, (H - pic.height) // 2
    im.alpha_composite(pic, (px, py))
    im.convert("RGB").save(out / name)
    print(name)


make("1-photos.png", "Your photos, on your PC",
     "Your whole library in a folder you choose, and a Photos window to look through it.", "photos-window.png")
make("2-notes.png", "Read your notes",
     "Search and read your notes, with their checklists, tables and pictures.", "notes-window.png")
make("3-drive.png", "Files, both ways",
     "A full copy of your Drive, or only the folders you pick, synced in both directions.", "drive-folders.png")
make("4-panel.png", "Quietly in the tray",
     "Skyfold syncs in the background and shows what it did.", "flyout-dark.png", title_width=760)
make("5-safe.png", "Nothing lost by surprise",
     "Big deletions wait for your OK, and deleted files go to the Recycle Bin.", "delete-confirm.png")
make("6-first-run.png", "Your folder, your layout",
     "One folder, by year, or by year and month.", "first-run.png")
make("7-settings.png", "Your way",
     "Light, Dark, OLED and Stealth themes, and changes that apply at once.", "settings-general.png")


def hero(name: str, src: str) -> None:
    """The 16:9 Super hero art shown above the trailer: the Photos window on the backdrop, no title
    and no logo (Partner Center: it must not include the product's title)."""
    im = BASE.copy()
    pic = card(Image.open(shots / src), (1500, 940))
    im.alpha_composite(pic, ((W - pic.width) // 2, (H - pic.height) // 2))
    im.convert("RGB").save(out / name)
    print(name)


hero("hero-16x9.png", "photos-window.png")
