"""Hand-written kernels against their Blood twins.

`library(names)` builds a copy of the engine in which those kernels answer "not here", as they do on
other processors, so the twins run instead. As a script this file prints a digest of what a spread of
files decode and encode to, or with `time`, how long the interesting ones take:

    tools/w sh -c '$HOME/ti/venv/bin/python tests/oracle/jpeg_twins.py gain'
"""
from __future__ import annotations

import glob
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
GROUPS = {
    "idct": ["ti_x86_idct_full", "ti_x86_idct_corner"],
    "small": ["ti_x86_idct_half", "ti_x86_idct_quarter"],
    "color": ["ti_x86_ycc_h2v2", "ti_x86_ycc_h2v1", "ti_x86_ycc_h1v1", "ti_x86_zip4"],
    "fdct": ["ti_x86_fdct_row"],
    "split": ["ti_x86_split_420", "ti_x86_split_422", "ti_x86_split_444", "ti_x86_unzip4"],
    "refine": ["ti_x86_refine"],
    "fill": ["ti_x86_fill"],
    "pack": ["ti_x86_pack"],
}


def kernels() -> list[str]:
    found = []
    for path in glob.glob(os.path.join(ROOT, "core/asm/jpeg_*.S")):
        with open(path) as f:
            found += re.findall(r"^KERNEL (\w+)", f.read(), re.M)
    return sorted(found)


def library(names, tag: str) -> str:
    top = os.path.join(ROOT, "build", "twins", tag)
    shutil.rmtree(top, ignore_errors=True)
    os.makedirs(top)
    shutil.copytree(os.path.join(ROOT, "core"), os.path.join(top, "core"))
    for name in ("workspace.blood", "package.lock"):
        shutil.copy(os.path.join(ROOT, name), top)
    left = set(names)
    for path in glob.glob(os.path.join(top, "core/asm/*.S")):
        with open(path) as f:
            text = f.read()
        for name in names:
            text, n = re.subn(rf"^KERNEL {name}$", rf"KERNEL {name}\n    xor eax, eax\n    ret", text, flags=re.M)
            if n:
                left.discard(name)
        with open(path, "w", newline="\n") as f:
            f.write(text)
    assert not left, left
    out = os.path.join(top, "libturboimg.so")
    env = {**os.environ, "PATH": os.path.expanduser("~/.blood/bin") + ":" + os.environ["PATH"]}
    subprocess.run(["blood", "build", "turboimg", "--emit", "cdylib", "-o", out], cwd=top, env=env, check=True, capture_output=True)
    return out


def run(what: str, lib: str | None = None, threads: int | None = None):
    env = {**os.environ, "PYTHONPATH": os.path.join(ROOT, "bindings/python")}
    if lib:
        env["TURBOIMG_LIB"] = lib
    if threads:
        env["BLOOD_THREADS"] = str(threads)
    done = subprocess.run([sys.executable, __file__, what], env=env, check=True, capture_output=True, text=True)
    return json.loads(done.stdout)


SAMPLINGS = (("420", 2), ("422", 1), ("444", 0))


def picture(w, h, noise=0.0):
    import numpy as np
    y, x = np.mgrid[0:h, 0:w].astype("f4")
    a = np.stack([127 + 90 * np.sin(x / 37 + i) * np.cos(y / (23 + i)) + 30 * np.sin(x * y / 9000 + i) for i in range(4)], -1)
    a += np.random.default_rng(w * h).normal(0, 2 + noise, a.shape)
    a = a.clip(0, 255).astype("u1")
    a[..., 3] = 255
    return a


def digest():
    """Every kernel's paths: samplings, spaces, odd sizes, flat and noisy content, scans of all kinds."""
    import PIL
    import PIL.Image as Real
    import turboimg.Image as Ours
    import turboimg.JpegImagePlugin  # noqa: F401
    out = {}
    for w, h in ((1, 1), (17, 33), (333, 217), (1026, 770)):
        for noise in (0, 60):
            a = picture(w, h, noise)
            for mode in ("RGB", "L", "CMYK"):
                raw = a if mode == "CMYK" else a[..., :3] if mode == "RGB" else a[..., 0].copy()
                real, ours = Real.frombytes(mode, (w, h), raw.tobytes()), Ours.frombytes(mode, (w, h), raw.tobytes())
                for name, s in SAMPLINGS[:1] if mode == "L" else SAMPLINGS:
                    for q in (30, 90, 100):
                        for kw in ({}, {"progressive": True}, {"restart_marker_rows": 1, "progressive": True}, {"optimize": True}):
                            if (noise and kw) and w > 400:
                                continue  # Pillow itself runs out of buffer here
                            opts = {"quality": q, "subsampling": s, **kw}
                            file, mine = io.BytesIO(), io.BytesIO()
                            try:
                                real.save(file, "JPEG", **opts)
                            except OSError:
                                continue
                            ours.save(mine, "JPEG", **opts)
                            im = Ours.open(io.BytesIO(file.getvalue()))
                            im.load()
                            key = f"{w}x{h} {noise} {mode} {name} {opts}"
                            out[key] = [hashlib.sha1(b).hexdigest() for b in (mine.getvalue(), im.tobytes())]
    return out


def timings():
    import PIL
    import PIL.Image as Real
    import turboimg.Image as Ours
    import turboimg.JpegImagePlugin  # noqa: F401
    sys.path.insert(0, os.path.join(ROOT, "benchmarks"))
    import bench
    real = bench.photo(PIL, (4000, 3000))
    ours = Ours.frombytes("RGB", real.size, real.tobytes())
    out = {}

    def best(f, n=15):
        b = 1e9
        for _ in range(n):
            t = time.perf_counter()
            f()
            b = min(b, time.perf_counter() - t)
        return b * 1e3

    for name, kw in (("420", {"quality": 75}), ("444", {"quality": 90, "subsampling": 0}), ("prog 420", {"quality": 75, "progressive": True}),
                     ("prog 444", {"quality": 90, "subsampling": 0, "progressive": True})):
        b = io.BytesIO()
        real.save(b, "JPEG", **kw)
        data = b.getvalue()
        out["dec " + name] = best(lambda: Ours.open(io.BytesIO(data)).load())
        out["enc " + name] = best(lambda: ours.save(io.BytesIO(), "JPEG", **kw))
    return out


def gain():
    libs = {g: library(names, g) for g, names in GROUPS.items()}
    for threads in (None, 1):
        base = run("time", None, threads)
        print("threads", threads or "all", "| kernels:", *(f"{k} {v:.2f}" for k, v in base.items()))
        for g, lib in libs.items():
            t = run("time", lib, threads)
            print(f"  without {g}:", *(f"{k} {v:.2f} ({v / base[k]:.2f}x)" for k, v in t.items() if v / base[k] > 1.08))


if __name__ == "__main__":
    what = sys.argv[1]
    gain() if what == "gain" else print(json.dumps(digest() if what == "digest" else timings()))
