"""Crops, flips and turns that wait, chained with resizes and writes, against Pillow. Nothing is looked at
until the end, and then every step is."""
import random

import pytest
from parity import MODES, OurImage, RealImage, raster

from turboimg._core import plan, view

FILTERS = [0, 0, 1, 2, 3, 4, 5]


def pixel(im, rng):
    n = len(im.getbands())
    return rng.randrange(256) if n == 1 else tuple(rng.randrange(256) for _ in range(n))


def chain(Image, mode, size, seed, steps):
    """Every picture made on the way, as (mode, size, bytes)."""
    rng = random.Random(seed)
    made = [Image.frombytes(mode, size, raster(mode, size, seed))]
    for _ in range(steps):
        im = made[-1] if rng.random() < 0.8 else rng.choice(made)
        w, h = im.size
        k = rng.randrange(12)
        if k < 4:
            x0, y0 = rng.randrange(w), rng.randrange(h)
            x1, y1 = rng.randrange(x0, w) + 1, rng.randrange(y0, h) + 1
            if rng.random() < 0.3:
                x0, x1 = 0, w
            if rng.random() < 0.15:
                x0, y1 = x0 - 5, y1 + 3
            made.append(im.crop((x0, y0, x1, y1)))
        elif k < 8:
            made.append(im.transpose(rng.randrange(7)))
        elif k == 8:
            how = 0 if mode in ("1", "P", "PA") else rng.choice(FILTERS)
            box = None
            if rng.random() < 0.5:
                x, y = rng.random() * w / 2, rng.random() * h / 2
                box = (x, y, w - rng.random() * w / 3, h - rng.random() * h / 3)
            made.append(im.resize((rng.randrange(1, 71), rng.randrange(1, 71)), how, box))
        elif k == 9:
            if mode in ("1", "P", "PA") or mode.startswith("I;16"):
                made.append(im.copy())
            else:
                made.append(im.reduce((rng.randrange(1, 4), rng.randrange(1, 4))))
        elif k == 10:
            im.putpixel((rng.randrange(w), rng.randrange(h)), pixel(im, rng))
        else:
            other = rng.choice(made)
            im.paste(other, (rng.randrange(-5, w), rng.randrange(-5, h)))
    order = list(range(len(made)))
    rng.shuffle(order)
    out = {i: (made[i].mode, made[i].size, made[i].tobytes()) for i in order}
    return [out[i] for i in range(len(made))]


@pytest.mark.parametrize("mode", MODES)
def test_chains(mode, monkeypatch):
    if plan._WORTH < 1 << 40:
        monkeypatch.setattr(plan, "_WORTH", 1)
    for seed in range(60):
        size = random.Random(seed).choices(range(1, 71), k=2)
        ours, real = (chain(lib, mode, tuple(size), seed, 12) for lib in (OurImage, RealImage))
        for i, (a, b) in enumerate(zip(ours, real)):
            assert a == b, f"seed {seed}, picture {i}"


@pytest.mark.parametrize("mode", ["L", "RGB", "I;16", "F"])
def test_large_chains(mode, monkeypatch):
    if plan._WORTH < 1 << 40:
        monkeypatch.setattr(plan, "_WORTH", 1 << 18)
    for seed in range(25):
        ours, real = (chain(lib, mode, (700, 433), seed, 8) for lib in (OurImage, RealImage))
        for i, (a, b) in enumerate(zip(ours, real)):
            assert a == b, f"seed {seed}, picture {i}"


def test_every_pair(monkeypatch):
    if plan._WORTH < 1 << 40:
        monkeypatch.setattr(plan, "_WORTH", 1)
    data = random.Random(5).randbytes(23 * 17)
    for first in range(7):
        for second in range(7):
            ours, real = (lib.frombytes("L", (23, 17), data).crop((2, 3, 21, 14)).transpose(first)
                          .transpose(second).crop((1, 2, 9, 11)) for lib in (OurImage, RealImage))
            assert ours.size == real.size and ours.tobytes() == real.tobytes(), (first, second)


@pytest.mark.skipif(plan._WORTH > 1 << 40, reason="nothing waits")
def test_waits_and_lets_go():
    im = OurImage.frombytes("RGB", (1200, 900), bytes(1200 * 900 * 3))
    source = im.im.buf
    part = im.crop((150, 150, 1050, 750))
    assert type(part.im.plan) is view.View and source.shares == 2
    part.resize((64, 64), 3)
    assert part.im.plan is not None and source.shares == 2  # read in place, and given back
    im.putpixel((0, 0), (1, 2, 3))
    assert im.im.buf is source and part.im.plan is None  # making the part was cheaper than a copy of all
    small = im.crop((0, 0, 600, 300))
    assert small.im.plan is None and source.shares == 1  # wouldn't be worth keeping all of `im` for
    turned = im.transpose(2).transpose(4)
    assert turned.im.buf is source
    del turned, part, small
    assert source.shares == 1
