"""Package the Safari Bookmarks extension: dist/extension/<browser>/ (to load unpacked) and a zip each
(to upload to addons.mozilla.org / the Chrome Web Store / Edge Add-ons).

    python extension/build.py
"""
import json
import shutil
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "dist" / "extension"
FILES = ["background.js", "organizer.js", "popup.html", "popup.js", "icons/16.png", "icons/32.png", "icons/48.png",
         "icons/128.png", "_locales/en/messages.json", "_locales/de/messages.json"]


def popup_tokens() -> str:
    """Use the app's design values at build time. The extension stays self-contained."""
    if __name__ == "__main__" and str(HERE.parent) not in sys.path:
        sys.path.insert(0, str(HERE.parent))
    from skyfold.ui.tokens import DARK, HUES, LIGHT, TOKENS, UI_FONT, action_colors

    def palette(theme, colours):
        keys = ("bg", "group", "surface", "text", "muted", "border", "focus", "warn_text",
                "warn_bg", "err_text", "err_bg")
        values = {k: colours[k] for k in keys}
        values["violet"] = HUES[theme]["violet"]
        for role in ("primary", "destructive"):
            for state in ("rest", "hover", "pressed"):
                fill, ink, edge = action_colors(colours, role, hot=state == "hover", down=state == "pressed")
                values[f"{role}-{state}"] = fill
                values[f"{role}-edge-{state}"] = edge
                values[f"{role}-ink"] = ink
        return "".join(f"--{key}:{value};" for key, value in values.items())

    def family(name):
        return ", ".join(f'"{f}"' if " " in f else f for f in [UI_FONT["family"], *TOKENS["font"][name]])

    size, radius, typo = TOKENS["size"], TOKENS["radius"], TOKENS["type"]
    lengths = {
        "width": size["tray_panel"]["width"], "control": size["control_height"], "icon": size["icon_grid"],
        "card": radius["card"], "round": radius["control"], "pill": radius["pill"],
        **{k: TOKENS["space"][k] for k in ("xxs", "xs", "s", "m", "l")},
        **{k: typo[k]["size"] for k in ("title", "subtitle", "label", "caption")},
    }
    values = "".join(f"--{k}:{v}px;" for k, v in lengths.items())
    fonts = (f"--font:{family('text')};--display:{family('display')};"
             f"--strong:{typo['body_strong']['weight']};--stroke:{size['icon_stroke']};")
    faces = "".join(f'@font-face{{font-family:"{UI_FONT["family"]}";font-weight:{weight};'
                    f'src:url("fonts/{file}") format("truetype");font-display:swap;}}'
                    for weight, file in UI_FONT["files"].items())
    return (faces + ":root{" + values + fonts + palette("light", LIGHT) + "}\n"
            "@media (prefers-color-scheme:dark){:root{" + palette("dark", DARK) + "}}\n")


def build(browser: str, manifest: str, drop: tuple = ()) -> Path:
    folder = OUT / browser
    shutil.rmtree(folder, ignore_errors=True)
    for f in FILES:
        (folder / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(HERE / f, folder / f)
    (folder / "tokens.css").write_text(popup_tokens(), encoding="utf-8")
    from skyfold.ui.tokens import FONT_DIR, UI_FONT

    (folder / "fonts").mkdir(exist_ok=True)
    for name in (*UI_FONT["files"].values(), UI_FONT["license"]):
        shutil.copy2(FONT_DIR / name, folder / "fonts" / name)
    data = json.loads((HERE / manifest).read_text(encoding="utf-8"))
    for k in drop:  # e.g. the store gives the extension its own id: no development key
        data.pop(k, None)
    (folder / "manifest.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    archive = OUT / f"skyfold-safari-bookmarks-{browser}-{data['version']}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(folder).as_posix())
    return archive


if __name__ == "__main__":
    print(build("firefox", "manifest.firefox.json"))
    print(build("chrome", "manifest.chrome.json"))  # to load unpacked (stable id from its key)
    print(build("store", "manifest.chrome.json", drop=("key",)))  # Edge Add-ons / Chrome Web Store upload
    sys.exit(0)
