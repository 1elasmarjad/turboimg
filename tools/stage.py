"""Copies the engine's source without sharp's half to build/python-engine, for the Python package's build.

The Python package never calls `core/sharp`, and that folder follows libvips, whose licence is the LGPL. Leaving
it out keeps the question that raises (see THIRD_PARTY.md) away from the wheel, and makes the wheel smaller.
"""
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "build/python-engine"
SKIP = {ROOT / "core/sharp", ROOT / "core/exports/sharp.blood"}


def main():
    want = {}
    for path in [ROOT / "workspace.blood", ROOT / "package.lock", *(ROOT / "core").rglob("*")]:
        if path.is_file() and not SKIP & {path, *path.parents}:
            want[path.relative_to(ROOT)] = path
    if (OUT / "core").exists():
        for old in (OUT / "core").rglob("*"):
            if old.is_file() and old.relative_to(OUT) not in want:
                old.unlink()
    for name, path in want.items():
        to = OUT / name
        if not to.exists() or to.read_bytes() != path.read_bytes():  # what hasn't changed isn't compiled again
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, to)
    print(OUT)


if __name__ == "__main__":
    main()
