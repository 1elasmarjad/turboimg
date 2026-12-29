"""Damages real image files and decodes them with turboimg, checking three things:
the process never dies, the engine never traps, and we accept or reject what Pillow does.

    tools/dev.sh py fuzz/fuzz.py [--seconds 40] [--workers 4] [--seed 1] [--formats jpg,png,gif]
    tools/dev.sh py fuzz/fuzz.py --replay FILE

Files that break us are saved to build/fuzz/. Runs with one seed repeat exactly.
"""
from __future__ import annotations

import argparse
import collections
import glob
import io
import os
import random
import subprocess
import sys
import time
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "build", "fuzz")
SOURCES = [os.environ.get("PILLOW_SRC", "") + "/Tests/images", os.environ.get("SHARP_SRC", "") + "/test/fixtures"]
INTERESTING = (0, 1, 2, 0x7F, 0x80, 0xFE, 0xFF)
MAX_PIXELS = 4_000_000


def corpus(formats):
    files = []
    for root in SOURCES:
        for ext in formats:
            files += [f for f in glob.glob(f"{root}/**/*.{ext}", recursive=True) if 0 < os.path.getsize(f) < 200_000]
    return sorted(files)


def damage(data: bytes, rng: random.Random) -> bytes:
    b = bytearray(data)
    for _ in range(rng.choice((1, 1, 2, 4, 16))):
        # Headers decide how the rest is read, so half the damage goes there.
        at = rng.randrange(min(len(b), 128) if rng.random() < 0.5 else len(b)) if b else 0
        kind = rng.randrange(6)
        if kind == 0 and b:
            b[at] ^= 1 << rng.randrange(8)
        elif kind == 1 and b:
            b[at] = rng.choice(INTERESTING)
        elif kind == 2:
            del b[at:]
        elif kind == 3:
            del b[at:at + rng.randrange(1, 40)]
        elif kind == 4:
            b[at:at] = b[at:at + rng.randrange(1, 40)]
        else:
            b[at:at + 4] = rng.randbytes(4)
    return bytes(b)


def decode(Image, data):
    """(mode, size, pixels) or the exception's class name."""
    try:
        im = Image.open(io.BytesIO(data))
        if im.size[0] * im.size[1] > MAX_PIXELS:
            return "too big"
        im.load()
        return im.mode, im.size, im.tobytes()
    except RuntimeError as e:
        if "engine trap" not in str(e):
            return type(e).__name__
        return f"TRAP {e}"
    except Exception as e:  # noqa: BLE001
        return type(e).__name__


def worker(seed, seconds, formats):
    import PIL.Image
    import turboimg.Image

    warnings.simplefilter("ignore")
    rng, files, tally = random.Random(seed), corpus(formats), collections.Counter()
    end = time.monotonic() + seconds
    current = os.path.join(OUT, f"current-{seed}.bin")
    while time.monotonic() < end:
        path = rng.choice(files)
        data = damage(open(path, "rb").read(), rng)
        with open(current, "wb") as f:  # what to blame if this process dies
            f.write(data)
        ours, real = decode(turboimg.Image, data), decode(PIL.Image, data)
        tally["runs"] += 1
        if isinstance(ours, str) and ours.startswith("TRAP"):
            kind = "trap"
        elif isinstance(ours, str) != isinstance(real, str):
            kind = "accepts" if isinstance(real, str) else "rejects"
        elif ours != real and not isinstance(ours, str):
            kind = "pixels"
        else:
            continue
        tally[kind] += 1
        if tally[kind] <= 20:
            name = f"{kind}-{seed}-{tally['runs']}{os.path.splitext(path)[1]}"
            with open(os.path.join(OUT, name), "wb") as f:
                f.write(data)
            say = lambda r: r if isinstance(r, str) else f"{r[0]} {r[1]}"
            print(f"{name}: from {os.path.basename(path)}: Pillow {say(real)}, ours {say(ours)}", flush=True)
    os.unlink(current)
    print("TALLY", dict(tally), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=40)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--formats", default="jpg,jpeg,png,gif,webp,bmp,tif,tiff,tga,pcx,ppm,sgi,ico,psd,fli,xbm,msp,im,dds,jp2,j2k")
    ap.add_argument("--worker", type=int)
    ap.add_argument("--replay")
    o = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    formats = o.formats.split(",")
    if o.replay:
        import PIL.Image
        import turboimg.Image

        data = open(o.replay, "rb").read()
        for name, mod in (("Pillow", PIL.Image), ("ours", turboimg.Image)):
            r = decode(mod, data)
            print(name, r if isinstance(r, str) else (r[0], r[1], hash(r[2])))
        return 0
    if o.worker is not None:
        worker(o.worker, o.seconds, formats)
        return 0
    base = [sys.executable, os.path.abspath(__file__), "--seconds", str(o.seconds), "--formats", o.formats]
    procs = [(s, subprocess.Popen([*base, "--worker", str(s)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace"))
             for s in range(o.seed * 1000, o.seed * 1000 + o.workers)]
    total, bad = collections.Counter(), 0
    for s, p in procs:
        try:
            out = p.communicate(timeout=o.seconds + 60)[0]
        except subprocess.TimeoutExpired:
            p.kill()
            out, bad = p.communicate()[0], bad + 1
            print(f"worker {s} HUNG on build/fuzz/current-{s}.bin")
        for line in out.splitlines():
            if line.startswith("TALLY"):
                total.update(eval(line[6:]))  # noqa: S307 - our own worker's dict
            elif line.startswith(("trap-", "accepts-", "rejects-", "pixels-", "Traceback", " ")):  # not libtiff's chatter
                print(line)
        if p.returncode and p.returncode > 0 or p.returncode < 0:
            bad += 1
            print(f"worker {s} DIED (exit {p.returncode}) on build/fuzz/current-{s}.bin")
    print(dict(total))
    return 1 if bad or total["trap"] else 0


if __name__ == "__main__":
    sys.exit(main())
