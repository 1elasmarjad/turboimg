"""turboimg against Pillow, in one process, on the same inputs.

    tools/dev.sh bench benchmarks/bench.py [-k TEXT] [--size 1920x1080] [--json OUT] [--budget 0.2]

Each case runs alternately on both libraries until its time budget is spent. The figure is the
median. `speedup` is Pillow's median over ours. A case that raises is reported, never skipped.
"""
from __future__ import annotations

import argparse
import gc
import importlib
import io
import json
import math
import os
import pkgutil
import platform
import statistics
import sys
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
CASES: list[tuple[str, str, object, object]] = []


def case(domain: str, name: str, setup=None):
    """Registers `fn(P, x)`. `P` holds one library's modules; `x` is `setup(P, size)`, untimed."""

    def add(fn):
        CASES.append((domain, name, setup or photo, fn))
        return fn

    return add


def modules(root: str):
    P = types.SimpleNamespace(name=root)
    for m in ("Image", "ImageChops", "ImageColor", "ImageDraw", "ImageEnhance", "ImageFilter", "ImageFont", "ImageMath",
              "ImageMorph", "ImageOps", "ImageSequence", "ImageStat", "ImageTransform"):
        try:
            setattr(P, m, importlib.import_module(f"{root}.{m}"))
        except ImportError as e:
            print(f"note: {root}.{m}: {e}", file=sys.stderr)
    P.Image.init()
    return P


_photo: dict = {}


def photo_bytes(size) -> bytes:
    """A photo-like RGB raster: smooth shapes, edges and sensor noise. Same bytes every run."""
    if size not in _photo:
        import numpy as np

        w, h = size
        rng = np.random.default_rng(7)
        y, x = np.mgrid[0:h, 0:w].astype(np.float32)
        base = np.stack([
            128 + 90 * np.sin(x / w * 7 + y / h * 3), 120 + 80 * np.cos(y / h * 9 - x / w * 2),
            110 + 100 * np.sin((x + y) / (w + h) * 11)], axis=-1)
        for _ in range(24):
            cx, cy, r = rng.integers(0, w), rng.integers(0, h), rng.integers(h // 30 + 2, h // 5 + 4)
            base[(x - cx) ** 2 + (y - cy) ** 2 < r * r] = rng.integers(0, 256, 3)
        _photo[size] = np.clip(base + rng.normal(0, 4, base.shape), 0, 255).astype(np.uint8).tobytes()
    return _photo[size]


def photo(P, size, mode="RGB"):
    im = P.Image.frombytes("RGB", size, photo_bytes(size))
    if mode == "RGBA":
        im = im.convert("RGBA")
        im.putalpha(P.Image.linear_gradient("L").resize(size))
        return im
    return im if mode == "RGB" else im.convert(mode)


def of_mode(mode):
    return lambda P, size: photo(P, size, mode)


def encoded(fmt, **opts):
    """The same file for both libraries, written by real Pillow."""

    def setup(P, size):
        import PIL.Image

        out = io.BytesIO()
        PIL.Image.frombytes("RGB", size, photo_bytes(size)).save(out, fmt, **opts)
        return out.getvalue()

    return setup


def finish(result):
    """Makes lazy results do their work, so both sides are timed to finished pixels."""
    if type(result) in (tuple, list) and len(result) <= 4:  # the bands of `split`
        for part in result:
            finish(part)
        return result
    force = getattr(getattr(result, "_im", None), "force", None)
    if force:
        force()
    return result


def measure(fn, args, budget):
    """Interleaves the libraries. Returns the median seconds for each."""
    times = [[] for _ in args]
    spent = 0.0
    gc.collect()
    gc.disable()
    try:
        for i, a in enumerate(args):  # warm up
            finish(fn(*a))
        while spent < budget * len(args) or min(map(len, times)) < 5:
            for i, a in enumerate(args):
                t = time.perf_counter()
                finish(fn(*a))
                t = time.perf_counter() - t
                times[i].append(t)
                spent += t
            if spent > 20 * budget * len(args) and min(map(len, times)) >= 3:
                break
    finally:
        gc.enable()
    return [statistics.median(t) for t in times]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-k", default="")
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--json")
    ap.add_argument("--budget", type=float, default=0.15)
    ap.add_argument("--list", action="store_true")
    o = ap.parse_args()
    import cases

    for m in pkgutil.iter_modules(cases.__path__):
        importlib.import_module(f"cases.{m.name}")
    picked = [c for c in CASES if o.k in f"{c[0]}/{c[1]}"]
    if o.list:
        print("\n".join(f"{c[0]}/{c[1]}" for c in picked))
        return
    size = tuple(map(int, o.size.split("x")))
    if os.environ.get("TI_FALLBACK"):  # development: time a new kernel before its neighbours exist
        sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tests"))
        import devfallback

        devfallback.install()
        print("FALLBACK ON: unwritten core calls run in the real Pillow; don't publish these figures")
    real, ours = modules("PIL"), modules("turboimg")
    rows, failed = [], []
    print(f"{'case':46} {'Pillow ms':>10} {'turbo ms':>10} {'speedup':>9}")
    for domain, name, setup, fn in picked:
        key = f"{domain}/{name}"
        try:
            a, b = measure(fn, [(real, setup(real, size)), (ours, setup(ours, size))], o.budget)
        except Exception as e:  # noqa: BLE001
            failed.append({"case": key, "error": f"{type(e).__name__}: {e}"})
            print(f"{key:46} FAILED {type(e).__name__}: {e}", flush=True)
            continue
        rows.append({"case": key, "pillow_ms": a * 1e3, "turboimg_ms": b * 1e3, "speedup": a / b})
        print(f"{key:46} {a * 1e3:10.3f} {b * 1e3:10.3f} {a / b:8.1f}x", flush=True)
    if rows:
        geo = math.exp(statistics.fmean(math.log(r["speedup"]) for r in rows))
        print(f"\n{len(rows)} cases, geometric mean {geo:.1f}x, {len(failed)} failed")
        if o.json:
            import PIL

            json.dump({
                "size": o.size, "pillow": PIL.__version__, "cpu": platform.processor() or platform.machine(),
                "threads": os.cpu_count(), "geomean": geo, "rows": rows, "failed": failed,
            }, open(o.json, "w"), indent=1)


if __name__ == "__main__":
    sys.modules["bench"] = sys.modules["__main__"]
    main()
