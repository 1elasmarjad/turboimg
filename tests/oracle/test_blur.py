"""Box, Gaussian and unsharp filters against Pillow's BoxBlur.c and UnsharpMask.c."""
import random

import PIL.Image
import PIL.ImageFilter
import pytest
import turboimg.Image
import turboimg.ImageFilter
from parity import both, same, SIZES, words

BLUR_MODES = ("L", "LA", "La", "RGB", "RGBA", "RGBa", "RGBX", "CMYK")
RADII = (0, 0.1, 0.5, 0.999, 1, 1.3, 2, 5, 7.25, 31, 62.9, 63, 64, 127, 128, 128.7, 129, 300, 5000)
SHAPES = SIZES + ((1, 40), (40, 1), (2, 3), (31, 70), (32, 32), (257, 8), (8, 257), (1200, 37), (37, 1200))


def core(im, name, *args):
    """Result bytes, padding included, or the error."""
    try:
        r = getattr(im.im, name)(*args)
    except Exception as e:  # noqa: BLE001
        return type(e), words(e)
    raw = {"RGB": "RGBX", "LA": "LA"}.get(r.mode, r.mode)
    return r.mode, r.size, im._new(r).tobytes("raw", raw)


def check(mode, size, name, *args, seed=0):
    a, b = both(mode, size, seed)
    x, y = core(a, name, *args), core(b, name, *args)
    if x != y:
        if isinstance(x[0], str) and isinstance(y[0], str):
            same(a._new(getattr(a.im, name)(*args)), b._new(getattr(b.im, name)(*args)), f"{name}{args}")
        raise AssertionError(f"{name}{args} {mode} {size}: Pillow {x[:2]} ours {y[:2]}")


@pytest.mark.parametrize("radius", RADII)
@pytest.mark.parametrize("mode", BLUR_MODES)
def test_box(mode, radius):
    for i, size in enumerate(SHAPES):
        check(mode, size, "box_blur", (radius, radius), 1 + i % 3, seed=i)


@pytest.mark.parametrize("radius", RADII)
@pytest.mark.parametrize("mode", ("L", "RGB", "RGBA"))
def test_gaussian(mode, radius):
    for i, size in enumerate(SHAPES):
        check(mode, size, "gaussian_blur", (radius, radius), seed=i)


def test_random():
    rng = random.Random(11)
    for i in range(400):
        size = rng.randint(1, 400), rng.randint(1, 400)
        r = [rng.choice((0, rng.random() * 3, rng.random() * 40, rng.random() * 400)) for _ in "xy"]
        name, args = rng.choice((("box_blur", (r, rng.randint(1, 5))), ("gaussian_blur", (r, rng.randint(1, 4)))))
        check(rng.choice(BLUR_MODES), size, name, (tuple(r)), *args[1:], seed=i)


@pytest.mark.parametrize("radius", (2.0**24, 2.0**24 + 2, 1e8, 2.0**30, 2.0**31 - 128))
def test_huge_radius(radius):
    for size in ((1, 1), (5, 3), (40, 70)):
        for mode in ("L", "RGBA"):
            check(mode, size, "box_blur", (radius, radius), 2)
            check(mode, size, "box_blur", (radius, 0), 1)


def test_threaded_sizes():
    """Big enough for every way of splitting the work: bands with spare rows, and strips."""
    for size in ((1920, 1080), (333, 2000), (4001, 150)):
        for mode in ("L", "RGB"):
            for r in (0.7, 3, 17, 90, 200):
                check(mode, size, "gaussian_blur", (r, r))
                check(mode, size, "box_blur", (0, r), 2)
                check(mode, size, "box_blur", (r, 0), 2)


@pytest.mark.parametrize("size", ((961, 541), (1441, 811), (513, 700), (1025, 129), (1919, 1079), (450, 1100)))
def test_tile_edges(size):
    """Sizes just past those of tiles, strips and pieces, and radii around where small tiles are given up."""
    for i, mode in enumerate(("L", "RGB", "RGBA")):
        for r, passes in ((4, 3), (4.4, 3), (5, 3), (14, 1), (15, 1), (15.5, 1), (16, 1), (1, 8), (1, 9), (60, 3)):
            check(mode, size, "box_blur", (r, r), passes, seed=i)
        check(mode, size, "box_blur", (40, 1), 2, seed=i)
        check(mode, size, "box_blur", (1, 40), 2, seed=i)
        check(mode, size, "unsharp_mask", 1.5, 120, 2, seed=i)
        check(mode, size, "unsharp_mask", 12, 120, 2, seed=i)


@pytest.mark.parametrize("size", ((40, 30), (1300, 900)))
def test_nearly_opaque(size):
    """A constant fourth byte is guessed from a few rows. One pixel elsewhere has to undo that."""
    w, h = size
    for x, y in ((0, 0), (w - 1, h - 1), (w // 3, h // 3), (w - 1, 1), (3, h - 2)):
        for radius in (1, 9):
            for args in (("gaussian_blur", (radius, radius)), ("box_blur", (radius, 0), 2), ("unsharp_mask", radius, 150, 3)):
                got = []
                for a in both("RGB", size, 3):
                    a = a.convert("RGBA")
                    a.putpixel((x, y), (9, 200, 30, 7))
                    got.append(core(a, *args))
                assert got[0] == got[1], (x, y, args)


@pytest.mark.parametrize("percent", (0, 1, 37, 99, 100, 150, 1024, 25599, 25600, 25601, 8421504, 8421505, 2**31 - 1, -1, -80, -300, -(2**31)))
def test_unsharp(percent):
    for i, size in enumerate(SHAPES):
        for mode in ("L", "RGB", "RGBA", "LA"):
            for threshold in ((0, 3), (-5, 255), (1, 254), (300, 17))[i % 4]:
                check(mode, size, "unsharp_mask", (0, 0.3, 2, 9.5, 200)[i % 5], percent, threshold, seed=i)


def test_unsharp_threaded():
    for mode in ("L", "RGB"):
        for r in (1, 2, 40):
            check(mode, (1920, 1080), "unsharp_mask", r, 150, 3)


def test_unsharp_random():
    rng = random.Random(5)
    for i in range(60):
        args = rng.random() * 4, rng.randint(-500, 500), rng.randint(-1, 40)
        check("L", (256, 300), "unsharp_mask", *args, seed=i)


@pytest.mark.parametrize("mode", ("1", "P", "I", "F", "I;16", "YCbCr", "LAB", "HSV", "PA", "L"))
def test_errors(mode):
    for args in (((1, 1),), ((1, 1), 0), ((1, 1), -3), ((-1, 1),), ((1, float("nan")),), ((1, 2.0**31),),
                 ((float("inf"), 1),), (3,), ((1, 2, 3),), (("a", 1),), ((1, 1), 1.5), ((1, 1), 2**40), ("ab",)):
        for name in ("box_blur", "gaussian_blur"):
            check(mode, (7, 5), name, *args)
            check(mode, (0, 5), name, *args)
