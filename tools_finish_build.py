"""Install only the two program entries of a completed local onedir build.

The per-copy data directory stays in place even on interruption. Source, saved
program and destination are on the same volume, so every move is a rename.
"""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path


def finish_build(dist: Path, stage_name: str) -> None:
    if not re.fullmatch(r"\.skyfold-build-[0-9a-f]{32}", stage_name):
        raise ValueError("Invalid build folder")
    if dist.is_symlink() or dist.is_junction():
        raise ValueError("Refusing a redirected dist folder")
    dist = dist.resolve(strict=True)
    stage = dist / stage_name
    fresh = stage / "Skyfold"
    app = dist / "Skyfold"
    previous = stage / "previous"
    names = ("Skyfold.exe", "_internal")
    for path in (stage, fresh, app, previous, *(d / n for d in (app, fresh) for n in names)):
        if path.is_symlink() or path.is_junction() or path.resolve() != path:
            raise ValueError(f"Refusing a redirected build path: {path}")
    if not (fresh / names[0]).is_file() or not (fresh / names[1]).is_dir():
        raise ValueError("Incomplete PyInstaller output")
    if (app / names[0]).is_dir() or (app / names[1]).is_file():
        raise ValueError("Unexpected program layout")
    app.mkdir(exist_ok=True)
    previous.mkdir()  # a leftover copy, if any, is never reused or removed
    moved = []
    try:
        for source, dest in ((app, previous), (fresh, app)):
            for name in names:
                source_path, target = source / name, dest / name
                if source == app and not source_path.exists():
                    continue
                if target.exists():
                    raise FileExistsError(target)
                source_path.rename(target)
                moved.append((source_path, target))
    except BaseException:
        for original, current in reversed(moved):
            try:
                if not original.exists():
                    current.rename(original)
            except OSError as exc:
                print(f"Could not restore {original}. Kept {current}: {exc}", file=sys.stderr)
        raise

    # Only the program we just replaced. rmdir refuses any other contents.
    try:
        (previous / names[0]).unlink(missing_ok=True)
        old_libs = previous / names[1]
        if old_libs.is_dir() and old_libs.resolve() == old_libs:
            shutil.rmtree(old_libs)
        previous.rmdir()
        fresh.rmdir()
        stage.rmdir()
    except OSError as exc:
        print(f"Build installed. Some build files remain in {stage}: {exc}", file=sys.stderr)


if __name__ == "__main__":
    finish_build(Path(__file__).resolve().parent / "dist", sys.argv[1])
