"""Files must come out the same however many threads made them, so that they don't change from one machine to
the next. Each child process makes the same files with its own `BLOOD_THREADS` and prints their digests."""

import json
import os
import subprocess
import sys

import pytest

CHILD = """
import hashlib, io, json, random
import turboimg
from turboimg import Image, ImageFilter

random.seed(5)
def picture(mode, w, h):
    small = Image.frombytes("RGBA", (w // 9 + 1, h // 9 + 1), random.Random(3).randbytes((w // 9 + 1) * (h // 9 + 1) * 4))
    return small.resize((w, h), Image.Resampling.BICUBIC).convert(mode)

out = {}
def keep(name, im, fmt, **how):
    f = io.BytesIO()
    im.save(f, fmt, **how)
    out[name] = f"{hashlib.sha1(f.getvalue()).hexdigest()} {len(f.getvalue())}"

big = {m: picture(m, 1800, 1300) for m in ("RGB", "RGBA", "L")}
for m, im in big.items():
    for level in (1, 6, 9):
        keep(f"png {m} {level}", im if level < 9 else im.crop((0, 0, 900, 700)), "PNG", compress_level=level)
    keep(f"tiff deflate {m}", im, "TIFF", compression="tiff_adobe_deflate")
    keep(f"webp {m}", im.crop((0, 0, 900, 700)), "WEBP")
    keep(f"tiff lzw {m}", im, "TIFF", compression="tiff_lzw")
keep("png wide", picture("RGB", 9000, 600), "PNG")
for q in (30, 90):
    for more in ({}, {"progressive": True}, {"optimize": True}):
        keep(f"jpeg {q} {more}", big["RGB"], "JPEG", quality=q, **more)
for n, method in enumerate(Image.Quantize):
    if method.name == "LIBIMAGEQUANT":
        continue
    im = big["RGBA" if method.name == "FASTOCTREE" else "RGB"].quantize(64, method, kmeans=2)
    keep(f"png {method.name}", im, "PNG")
frames = [big["RGB"].resize((500, 400)).rotate(a) for a in (0, 9, 18, 27)]
keep("gif", frames[0], "GIF", save_all=True, append_images=frames[1:])
keep("webp animated", frames[0], "WEBP", save_all=True, append_images=frames[1:])
for name, im in (("blur", big["RGB"].filter(ImageFilter.GaussianBlur(7))), ("rank", big["L"].filter(ImageFilter.MedianFilter(5))),
                 ("rotate", big["RGB"].rotate(13, Image.Resampling.BICUBIC)), ("float", big["L"].convert("F").resize((777, 555)))):
    out[name] = hashlib.sha1(im.tobytes()).hexdigest()
print(json.dumps(out))
"""


def made(threads):
    env = dict(os.environ, BLOOD_THREADS=str(threads))
    run = subprocess.run([sys.executable, "-c", CHILD], env=env, capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


@pytest.fixture(scope="module")
def alone():
    return made(1)


@pytest.mark.parametrize("threads", [3, 24])
def test_same_files(alone, threads):
    other = made(threads)
    assert {k: (alone[k], v) for k, v in other.items() if v != alone[k]} == {}
