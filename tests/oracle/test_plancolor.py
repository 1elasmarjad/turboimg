"""Chains of conversions, tables, matrices and bands, against Pillow. Images are kept, reused, read halfway
and written to, since a waiting image must never see what happens to its source later."""
import random
import threading

import PIL.ImageOps
import pytest
import turboimg.ImageOps
from parity import OurImage, RealImage, both, same
from turboimg._core import plancolor

SIZE = (330, 270)
MATRICES = ((0.4, 0.3, 0.2, 5, 0.1, 0.8, 0.1, 0, 0.2, 0.2, 0.5, -3), (0.3, 0.6, 0.1, 0))
TARGETS = {
    "L": ("1", "LA", "RGB", "RGBA", "I", "F", "CMYK", "YCbCr", "HSV", "I;16"),
    "RGB": ("L", "LA", "RGBA", "RGBX", "I", "F", "CMYK", "YCbCr", "HSV", "I;16"), "RGBA": ("L", "LA", "RGB", "RGBa", "CMYK"),
    "LA": ("L", "RGB", "RGBA"), "YCbCr": ("RGB", "L"), "HSV": ("RGB",), "CMYK": ("RGB",), "I": ("L", "F"), "F": ("L",), "I;16": ("L", "I"),
    "RGBa": ("RGBA",), "RGBX": ("RGB", "L")}


@pytest.fixture(autouse=True)
def plan_small_images(monkeypatch):
    monkeypatch.setattr(plancolor, "_WORTH", 1)


def table(rng, n):
    kind = rng.randrange(4)
    one = [255 - i for i in range(256)] if kind == 0 else [min(255, i * 2) for i in range(256)] if kind == 1 else [
        rng.randrange(256) for _ in range(256)] if kind == 2 else [i & 0xF0 for i in range(256)]
    return one * n if rng.random() < 0.6 else [rng.randrange(256) for _ in range(256 * n)]


def chain(Image, Ops, mode, seed):
    rng = random.Random(seed)
    n = len(RealImage.new(mode, (1, 1)).getbands())
    start = Image.frombytes(mode, SIZE, random.Random(5).randbytes(SIZE[0] * SIZE[1] * n))
    pixels = start.load()
    pool, seen = [start], []
    for _ in range(rng.randrange(3, 12)):
        im = rng.choice(pool[-3:])
        k = rng.randrange(12)
        if k <= 2:
            pool.append(im.convert(rng.choice(TARGETS[im.mode]), dither=0) if im.mode in TARGETS else im)
        elif k == 3 and im.mode in ("L", "RGB", "RGBA", "LA", "CMYK", "YCbCr", "HSV"):
            pool.append(im.point(table(rng, len(im.getbands()))))
        elif k == 4 and im.mode in ("L", "RGB"):
            pool.append(Ops.invert(im))
        elif k == 5 and im.mode == "RGB":
            m = rng.choice(MATRICES)
            pool.append(im.convert("L" if len(m) == 4 else "RGB", m))
        elif k == 6 and im.mode in ("RGB", "RGBA", "LA", "CMYK"):
            pool.append(im.getchannel(rng.randrange(len(im.getbands()))))
        elif k == 7 and im.mode in ("RGB", "RGBA", "LA", "CMYK"):
            bands = list(im.split())
            if rng.random() < 0.3:
                seen.append(bands[-1].tobytes())
            for i in range(len(bands)):
                if rng.random() < 0.4:
                    bands[i] = bands[i].point(table(rng, 1))
                elif rng.random() < 0.2:
                    bands[i] = Image.new("L", im.size, rng.randrange(256))
            if rng.random() < 0.7:
                rng.shuffle(bands)
            pool.append(Image.merge(im.mode, bands))
            pool += bands[:1]
        elif k == 8:
            seen.append(im.tobytes())
        elif k == 9:
            x, y, v = rng.randrange(SIZE[0]), rng.randrange(SIZE[1]), rng.randrange(256)
            if rng.random() < 0.5:
                pixels[x, y] = v if n == 1 else (v,) * n
            elif im.mode in ("L", "RGB"):
                im.putpixel((x % im.width, y % im.height), v if im.mode == "L" else (v, 1, 2))
        elif k == 10:
            pool.append(im.transpose(rng.randrange(7)))
        elif k == 11 and min(im.size) > 200:
            x, y = rng.randrange(20), rng.randrange(20)
            pool.append(im.crop((x, y, im.width - rng.randrange(20), im.height - y)))
    return [(im.mode, im.size, im.tobytes()) for im in pool], seen


@pytest.mark.parametrize("mode", ["L", "RGB", "RGBA", "LA", "CMYK", "YCbCr", "HSV"])
def test_chains(mode):
    for seed in range(120):
        a, b = (chain(Image, Ops, mode, seed) for Image, Ops in ((RealImage, PIL.ImageOps), (OurImage, turboimg.ImageOps)))
        assert a == b, seed
    assert not plancolor._held


def test_bands_in_every_order():
    a, b = both("RGBA", SIZE)
    for order in ((0, 1, 2, 3), (3, 2, 1, 0), (1, 1, 1, 1), (2, 0, 3, 1)):
        x, y = a.split(), b.split()
        same(RealImage.merge("CMYK", [x[i] for i in order]), OurImage.merge("CMYK", [y[i] for i in order]))
        same(x[order[0]], y[order[0]])


def test_large_split_runs_at_once():
    a, b = both("RGB", (4001, 2251))
    for p, q in zip(a.split(), b.split()):
        assert q.im.plan is None
        same(p, q)


def test_threads_read_one_waiting_image():
    a, b = both("RGB", (1200, 900))
    want = [p.tobytes() for p in a.split()], a.convert("L").point(list(range(255, -1, -1))).tobytes()
    for _ in range(30):
        bands, grey = b.split(), b.convert("L").point(list(range(255, -1, -1)))
        got = [None] * 8
        go = threading.Barrier(8)

        def read(i):
            go.wait()
            got[i] = grey.tobytes() if i > 5 else bands[i % 3].tobytes()

        threads = [threading.Thread(target=read, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert got == [want[0][i % 3] if i < 6 else want[1] for i in range(8)]


def test_waiting_images_hold_a_bounded_amount():
    kept = [OurImage.new("RGB", (1500, 1000), (i, 2, 3)).copy() for i in range(40)]
    for im in kept:
        im.putpixel((0, 0), (1, 1, 1))
    grey = [im.convert("L") for im in kept]
    assert sum(plancolor._held.values()) <= plancolor._HOLD + 6_000_000
    del kept, im
    assert [g.getpixel((5, 5)) for g in grey] == [RealImage.new("RGB", (1, 1), (i, 2, 3)).convert("L").getpixel((0, 0)) for i in range(40)]
    del grey
    assert not plancolor._held
