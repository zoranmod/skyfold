"""Build the disposable Chrome/Edge add-on and a standalone in-memory demo. No downloads."""

from __future__ import annotations

import argparse
import base64
import hashlib
import zipfile
from pathlib import Path

from skyfold.ui.tokens import DARK, HUES, LIGHT, TOKENS

HERE = Path(__file__).resolve().parent
SRC = HERE / "browser"
ART = HERE.parents[1] / "site" / "assets"


def declarations(values):
    return "".join(f"--{key}:{value};" for key, value in values.items())


def pixels(values):
    return {k: f"{v}px" for k, v in values.items() if isinstance(v, (int, float))}


def css():
    def palette(kind, data):
        return declarations({**data, "violet": HUES[kind]["violet"],
                             "shadow": TOKENS["shadow"][f"card_{kind}"], "color-mode": kind})

    def family(name):
        return ", ".join(f'"{s}"' if " " in s else s for s in TOKENS["font"][name])

    size, radius, font = TOKENS["size"], TOKENS["radius"], TOKENS["type"]
    distances = pixels({
        "line": TOKENS["space"]["xxs"] / 2,
        "round": radius["control"], "pill": radius["pill"], "card": radius["card"], "window": radius["window"],
        "heading": font["page_title"]["size"], "title": font["title"]["size"], "subtitle": font["subtitle"]["size"],
        "body": font["body"]["size"], "caption": font["caption"]["size"], "label": font["label"]["size"],
        "button": size["control_height"], "large-button": size["settings"]["tab"][1],
        "tray": size["tray_panel"]["width"], "settings": size["settings"]["width"],
        "column": size["settings"]["sidebar_width"], "list": size["settings"]["sidebar_width"],
        "dialog": size["dialog"]["min_width"],
    })
    common = declarations({
        **pixels(TOKENS["space"]), **distances,
        "weight": font["body"]["weight"], "strong": font["body_strong"]["weight"],
        "stroke": size["icon_stroke"],
        "text-font": family("text"), "display": family("display"), "mono": family("mono"),
        "shade": TOKENS["shadow"]["card_dark"], "hover-time": f'{TOKENS["motion"]["hover_in_ms"]}ms',
    })
    return (":root{" + common + palette("light", LIGHT) + "color-scheme:var(--color-mode);}\n"
            "@media (prefers-color-scheme: dark){:root{" + palette("dark", DARK) + "}}\n"
            + (SRC / "layout.css").read_text(encoding="utf-8"))


def digest(content: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(content.encode()).digest()).decode() + "'"


def build(path: Path):
    ext = path / "extension"
    ext.mkdir(parents=True, exist_ok=False)
    for name in ("open.js", "page.js", "sync.js", "manifest.json", "index.html"):
        (ext / name).write_text((SRC / name).read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    for name in ("icon-48.png", "icon-96.png"):
        (ext / name).write_bytes((ART / name).read_bytes())
    styles = css()
    (ext / "style.css").write_text(styles, encoding="utf-8", newline="\n")
    with zipfile.ZipFile(path / "Skyfold-Bookmark-Lab.zip", "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for source in sorted(ext.iterdir()):
            info = zipfile.ZipInfo(source.name)
            archive.writestr(info, source.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)

    html = (ext / "index.html").read_text(encoding="utf-8")
    script = "\n".join((ext / name).read_text(encoding="utf-8") for name in ("sync.js", "page.js"))
    policy = (f"default-src 'none'; script-src {digest(script)}; style-src {digest(styles)}; "
              "img-src data:; base-uri 'none'; form-action 'none'; connect-src 'none'; object-src 'none'")
    if "</script" in script.lower() or "</style" in styles.lower():
        raise ValueError("Unsafe inline source")
    html = html.replace('<link rel="stylesheet" href="style.css">',
                        f'<meta http-equiv="Content-Security-Policy" content="{policy}">\n<style>{styles}</style>')
    html = html.replace('<script defer src="sync.js"></script>', "").replace('<script defer src="page.js"></script>', "")
    icon = base64.b64encode((ext / "icon-96.png").read_bytes()).decode()
    html = html.replace('src="icon-96.png"', f'src="data:image/png;base64,{icon}"')
    html = html.replace("</body>", f"<script>{script}</script></body>")
    with (path / "Skyfold-Bookmark-Lab.html").open("x", encoding="utf-8", newline="\n") as f:
        f.write(html)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New output folder, e.g. dist/bookmarks-lab")
    build(parser.parse_args().output)
