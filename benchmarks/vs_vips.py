"""turboimg, Pillow and pyvips on whole jobs: file bytes in, file bytes or pixels out.

    tools/dev.sh bench benchmarks/vs_vips.py [--size 3840x2160] [--budget 1]

libvips rounds differently from Pillow, so the pixels differ slightly between the two; turboimg's are
Pillow's. Each job gives the same size and format everywhere. vips' operation cache is off, because
it would answer a repeated job without doing it. Threads are each library's default.
"""
from __future__ import annotations

import argparse
import io
import json
import statistics
import time

import PIL.Image
import PIL.ImageFilter
import PIL.ImageOps
import pyvips
import turboimg.Image
import turboimg.ImageFilter
import turboimg.ImageOps
from bench import photo_bytes

pyvips.cache_set_max(0)
OPTIONS = {"jpg": {"format": "JPEG", "quality": 80}, "png": {"format": "PNG", "compress_level": 6},
           "webp": {"format": "WEBP", "quality": 80, "method": 4}}
VIPS_OPTIONS = {"jpg": "[Q=80]", "png": "[compression=6]", "webp": "[Q=80,effort=4]"}


def pil_job(P, F, O, load, work, save):
    def job(files):
        im = P.open(io.BytesIO(files[load]))
        if work == "half":
            im = im.convert("RGB").resize((im.width // 2, im.height // 2), P.Resampling.LANCZOS)
        elif work == "thumb":
            im.thumbnail((320, 320), P.Resampling.LANCZOS)
        elif work == "blur":
            im = im.filter(F.GaussianBlur(4))
        elif work == "turn":
            im = im.transpose(P.Transpose.ROTATE_90)
        elif work == "grey":
            im = im.convert("L")
        elif work == "invert":
            im = O.invert(im)
        if not save:
            return im.tobytes()
        out = io.BytesIO()
        im.save(out, **OPTIONS[save])
        return out.getvalue()

    return job


def vips_job(load, work, save):
    def job(files):
        data = files[load]
        if work == "thumb":
            im = pyvips.Image.thumbnail_buffer(data, 320, height=320)
        else:
            im = pyvips.Image.new_from_buffer(data, "", access="random" if work == "turn" else "sequential")
            if work == "half":
                im = im.resize(0.5, kernel="lanczos3")
            elif work == "blur":
                im = im.gaussblur(4)
            elif work == "turn":
                im = im.rot270()
            elif work == "grey":
                im = im.colourspace("b-w")
            elif work == "invert":
                im = im.invert()
        return im.write_to_buffer("." + save + VIPS_OPTIONS[save]) if save else im.write_to_memory()

    return job


JOBS = [("jpg", None, None), ("png", None, None), ("webp", None, None), ("jpg", "thumb", "jpg"), ("jpg", "half", "jpg"),
        ("jpg", "half", "webp"), ("png", "half", "png"), ("jpg", "blur", "jpg"), ("jpg", "turn", "jpg"),
        ("jpg", "grey", "jpg"), ("jpg", "invert", "jpg")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--budget", type=float, default=0.5)
    ap.add_argument("--json")
    o = ap.parse_args()
    size = tuple(map(int, o.size.split("x")))
    source, files = PIL.Image.frombytes("RGB", size, photo_bytes(size)), {}
    for kind, options in OPTIONS.items():
        out = io.BytesIO()
        source.save(out, **options)
        files[kind] = out.getvalue()
    print(f"{'job':24} {'Pillow ms':>10} {'pyvips ms':>10} {'turbo ms':>10} {'x Pillow':>9} {'x pyvips':>9}")
    rows = []
    for load, work, save in JOBS:
        name = " > ".join(filter(None, (load, work, save or "pixels")))
        jobs = (pil_job(PIL.Image, PIL.ImageFilter, PIL.ImageOps, load, work, save), vips_job(load, work, save),
                pil_job(turboimg.Image, turboimg.ImageFilter, turboimg.ImageOps, load, work, save))
        times = [[], [], []]
        try:
            for job in jobs:
                job(files)
            end = time.perf_counter() + o.budget * 3
            while time.perf_counter() < end or len(times[0]) < 5:
                for job, t in zip(jobs, times):
                    start = time.perf_counter()
                    job(files)
                    t.append(time.perf_counter() - start)
        except Exception as e:  # noqa: BLE001
            print(f"{name:24} FAILED {type(e).__name__}: {e}", flush=True)
            continue
        p, v, t = (statistics.median(x) * 1e3 for x in times)
        rows.append({"job": name, "pillow_ms": p, "pyvips_ms": v, "turboimg_ms": t})
        print(f"{name:24} {p:10.2f} {v:10.2f} {t:10.2f} {p / t:8.1f}x {v / t:8.1f}x", flush=True)
    if o.json:
        json.dump({"size": o.size, "libvips": ".".join(str(pyvips.version(i)) for i in range(3)), "rows": rows}, open(o.json, "w"), indent=1)


if __name__ == "__main__":
    main()
