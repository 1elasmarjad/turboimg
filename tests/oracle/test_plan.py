"""Chains of steps that the planner combines, against Pillow, with writes to the source in between."""
import random

import pytest
from parity import OurImage, RealImage, words

import PIL.ImageChops
import PIL.ImageEnhance
import PIL.ImageOps
import turboimg.ImageChops
import turboimg.ImageEnhance
import turboimg.ImageOps
from turboimg._core import plan

SIZE = (300, 280)
LIBS = ((RealImage, PIL.ImageChops, PIL.ImageEnhance, PIL.ImageOps),
        (OurImage, turboimg.ImageChops, turboimg.ImageEnhance, turboimg.ImageOps))


@pytest.fixture(autouse=True)
def plan_these_sizes(monkeypatch):
    if plan._WORTH < 1 << 40:
        monkeypatch.setattr(plan, "_WORTH", 1 << 18)


def table(rng, bands):
    kind = rng.randrange(3)
    return [rng.randrange(256) if kind == 0 else 255 - i % 256 if kind == 1 else min(255, i % 256 * 2) for i in range(256 * bands)]


def chain(lib, mode, seed):
    Image, Chops, Enhance, Ops = lib
    rng = random.Random(seed)
    n = {"1": 1, "L": 1, "P": 1, "LA": 2}.get(mode, len(mode) if mode in ("RGB", "RGBA", "CMYK", "RGBX") else 3)
    im = Image.frombytes(mode, SIZE, random.Random(99).randbytes(SIZE[0] * SIZE[1] * n))
    start, seen = im, []
    for _ in range(rng.randrange(1, 7)):
        k = rng.randrange(11)
        flat = Image.new(mode, SIZE, tuple(rng.randrange(256) for _ in range(n)) if n > 1 else rng.randrange(256))
        f = rng.choice((0.0, 0.3, 1.0, 1.7, -0.5))
        if k == 0:
            im = im.point(table(rng, n))
        elif k == 1:
            im = Chops.invert(im)
        elif k == 2:
            im = Image.blend(im, flat, f)
        elif k == 3:
            im = Image.blend(flat, im, f)
        elif k == 4:
            im = Image.blend(start, im, f)
        elif k == 5:
            op = rng.choice((Chops.multiply, Chops.screen, Chops.difference, Chops.add_modulo, Chops.overlay, Chops.hard_light))
            im = op(im, flat) if rng.random() < 0.5 else op(flat, im)
        elif k == 6:
            im = Chops.add(im, start, 1.5, 7)
        elif k == 7 and mode in ("L", "RGB", "RGBA", "LA"):
            im = rng.choice((Enhance.Brightness, Enhance.Contrast))(im).enhance(f)
        elif k == 8:
            seen.append(im.tobytes())
        elif k == 9:
            start.putpixel((rng.randrange(300), 5), 3 if n == 1 else (3,) * n)
        elif k == 10:
            keep = im
            im = im.copy()
            im.paste(flat.crop((0, 0, 20, 20)), (4, 4))
            seen.append(keep.tobytes())
    return im.mode, im.size, [*seen, im.tobytes(), start.tobytes()]


@pytest.mark.parametrize("mode", ["L", "RGB", "RGBA", "LA", "CMYK", "YCbCr", "HSV", "LAB", "RGBX"])
def test_chains(mode):
    for seed in range(60):
        a, b = (chain(lib, mode, seed) for lib in LIBS)
        assert a == b, seed


@pytest.mark.parametrize("mode", ["1", "L", "P", "I", "F", "I;16", "LA", "RGB", "RGBA", "CMYK", "YCbCr", "HSV"])
def test_plain_colours(mode):
    for colour in (0, 1, 200, 255):
        for to in ("1", "L", "LA", "RGB", "RGBA", "CMYK", "YCbCr", "HSV", "I", "F", "P"):
            got = []
            for Image in (RealImage, OurImage):
                try:
                    im = Image.new(mode, SIZE, colour).convert(to)
                    got.append((im.mode, im.tobytes(), im.getpalette()))
                except Exception as e:  # noqa: BLE001
                    got.append((type(e), words(e)))
            assert got[0] == got[1], (mode, colour, to)


@pytest.mark.skipif(not plan.worth(1 << 20), reason="planning is off")
def test_steps_are_combined():
    im = OurImage.new("RGB", (800, 800), (1, 2, 3))
    im.putpixel((0, 0), (9, 9, 9))
    out = turboimg.ImageEnhance.Brightness(turboimg.ImageOps.invert(im)).enhance(1.5).point(lambda v: v // 2)
    assert out.im.plan is not None and out.im.plan.source is im.im.buf
    shares = im.im.buf.shares
    out.load()
    out.tobytes()
    assert out.im.plan is None and im.im.buf.shares == shares - 1
    del out
    assert im.im.buf.shares == 1
