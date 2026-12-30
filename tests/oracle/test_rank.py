"""Rank and mode filters, and `expand`, against Pillow's RankFilter.c, ModeFilter.c and Filter.c."""
import random

import numpy as np
import PIL.Image
import PIL.ImageFilter
import pytest
import turboimg.Image
import turboimg.ImageFilter
from parity import both, same, SIZES, words
from test_blur import check

BYTE_MODES = ("1", "L", "LA", "La", "RGB", "RGBA", "RGBX", "RGBa", "CMYK", "YCbCr", "LAB", "HSV")
SHAPES = SIZES[:-1] + ((1, 40), (40, 1), (2, 3), (8, 9), (9, 8), (31, 5), (32, 6), (33, 7), (257, 8), (300, 90))


def filtered(im, F, name, *args):
    try:
        r = im.filter(getattr(F, name)(*args))
    except Exception as e:  # noqa: BLE001
        return type(e), words(e)
    raw = {"RGB": "RGBX"}.get(r.mode, r.mode)
    return r.mode, r.size, r.tobytes("raw", raw)


def check_filter(mode, size, name, *args, seed=0):
    a, b = both(mode, size, seed)
    x, y = filtered(a, PIL.ImageFilter, name, *args), filtered(b, turboimg.ImageFilter, name, *args)
    if x != y:
        if isinstance(x[0], str) and isinstance(y[0], str):
            same(a.filter(getattr(PIL.ImageFilter, name)(*args)), b.filter(getattr(turboimg.ImageFilter, name)(*args)), f"{name}{args}")
        raise AssertionError(f"{name}{args} {mode} {size}: Pillow {x[:2]} ours {y[:2]}")


@pytest.mark.parametrize("rank", range(9))
def test_every_rank_of_3(rank):
    for i, size in enumerate(SHAPES):
        for mode in ("L", "RGB", "I", "F"):
            check_filter(mode, size, "RankFilter", 3, rank, seed=i)


@pytest.mark.parametrize("rank", range(25))
def test_every_rank_of_5(rank):
    for i, size in enumerate(SHAPES[:-1]):
        for mode in ("L", "RGBA", "I", "F"):
            check_filter(mode, size, "RankFilter", 5, rank, seed=i)


@pytest.mark.parametrize("mode", (*BYTE_MODES, "PA", "I", "F", "P", "I;16"))
def test_modes(mode):
    if mode == "I;16":  # Pillow's expand writes past the end of such images
        return check(mode, (30, 20), "rankfilter", 3, 1)
    for i, size in enumerate(SHAPES[:9]):
        for name, *args in (("MedianFilter", 3), ("MinFilter", 5), ("MaxFilter", 7), ("RankFilter", 7, 11), ("MedianFilter", 1)):
            check_filter(mode, size, name, *args, seed=i)


@pytest.mark.parametrize("n", (3, 5, 7, 9, 11, 15, 17, 31, 33, 63, 65, 101))
def test_extremes(n):
    for i, size in enumerate(SHAPES):
        if n > 33 and size[0] * size[1] > 3000:
            continue
        for mode in ("L", "RGB", "I", "F"):
            check_filter(mode, size, "MinFilter", n, seed=i)
            check_filter(mode, size, "MaxFilter", n, seed=i)


@pytest.mark.parametrize("n", (7, 9, 15, 31, 255, 257, 301))
def test_large_windows(n):
    rng = random.Random(n)
    for i, size in enumerate(((1, 1), (5, 3), (20, 13)) + (() if n > 31 else ((70, 40), (300, 9)))):
        for mode in ("L", "RGB", "LA", "I"):
            for rank in (1, n * n // 2, n * n - 2, rng.randrange(n * n)):
                check_filter(mode, size, "RankFilter", n, rank, seed=i)


def test_wide_strips():
    for n in (7, 9):
        check_filter("L", (900, 30), "MedianFilter", n)
        check_filter("RGB", (520, 30), "MedianFilter", n)


@pytest.mark.parametrize("mode", ("L", "1", "P", "I", "F"))
def test_inside(mode):
    """`rankfilter` alone: windows that fit, and a smaller result."""
    for i, size in enumerate(((3, 3), (5, 5), (40, 7), (7, 40), (33, 12), (70, 35))):
        for n in (1, 3, 5, 7):
            if n <= min(size):
                for rank in {0, 1 % (n * n), n * n // 2, n * n * 2 // 3, n * n - 1}:
                    check(mode, size, "rankfilter", n, rank, seed=i)


def floats(values, size, seed):
    rng = np.random.default_rng(seed)
    data = rng.choice(np.array(values, "<f4"), size[::-1]).tobytes()
    return PIL.Image.frombytes("F", size, data), turboimg.Image.frombytes("F", size, data)


@pytest.mark.parametrize("n", (3, 5, 7))
def test_strange_floats(n):
    """Zeros of both signs and NaN: which one comes out depends on the steps of the C code."""
    for values in ((0.0, -0.0), (0.0, -0.0, 1, -1), (float("nan"), 1, 2, 3), (float("inf"), float("-inf"), 1e-45, 0.0),
                   (float("nan"), -0.0, 0.0, 5)):
        for size in ((9, 9), (40, 21)):
            a, b = floats(values, size, n)
            for rank in (0, 1, n * n // 2, n * n - 1):
                x = filtered(a, PIL.ImageFilter, "RankFilter", n, rank)
                assert x == filtered(b, turboimg.ImageFilter, "RankFilter", n, rank), (values, size, rank)


@pytest.mark.parametrize("mode", ("1", "L", "P", "I", "F", "RGB", "LA", "PA"))
def test_expand(mode):
    for i, size in enumerate(((1, 1), (3, 2), (33, 31), (0, 4), (4, 0), (0, 0))):
        for margin in (0, 1, 2, 5, 40, -1, 23170, 2**31 - 1, 1.5, "x"):
            if margin == 23170 and size[0]:
                continue
            if margin == 23170:
                margin = 23171
            check(mode, size, "expand", margin, seed=i)
        a, b = both(mode, size, i)
        same(a._new(a.im.expand(3)), b._new(b.im.expand(3)))


def test_errors():
    for mode in ("L", "RGB", "I;16", "F", "PA"):
        for args in ((2, 0), (0, 0), (3, 9), (3, -1), (-3, 0), (-1, 0), (23171, 0), (2**31 - 1, 0), (2**31, 0), (2**32 - 1, 0),
                     (3.0, 1), (3, 1.0), ("x", 1), (9, 3)):
            check(mode, (7, 8), "rankfilter", *args)


def test_threaded_sizes():
    check_filter("RGB", (1200, 700), "MedianFilter", 3)
    check_filter("L", (1200, 700), "RankFilter", 5, 17)
    for name in ("MinFilter", "MaxFilter"):
        check_filter("L", (1200, 700), name, 9)
        check_filter("RGB", (640, 400), name, 21)


@pytest.mark.parametrize("n", (-7, 0, 1, 2, 3, 4, 5, 7, 15, 16, 17, 31, 101, 2**31))
def test_mode(n):
    for i, size in enumerate(SHAPES if abs(n) < 32 else ((1, 1), (9, 7), (40, 13))):
        for mode in ("L", "RGB", "LA", "1", "P"):
            check_filter(mode, size, "ModeFilter", n, seed=i)


@pytest.mark.parametrize("n", (3, 5))
def test_mode_flat(n):
    """Few distinct values make runs of every length."""
    for seed, levels in enumerate((2, 3, 5, 9, 20)):
        rng = np.random.default_rng(seed)
        for mode, px in (("L", 1), ("RGBA", 4)):
            data = (rng.integers(0, levels, (60, 90 * px)) * (255 // levels)).astype(np.uint8).tobytes()
            a, b = (m.Image.frombytes(mode, (90, 60), data) for m in (PIL, turboimg))
            same(a.filter(PIL.ImageFilter.ModeFilter(n)), b.filter(turboimg.ImageFilter.ModeFilter(n)))


@pytest.mark.parametrize("mode", ("I", "F", "I;16", "PA", "RGBA", "L"))
def test_mode_errors(mode):
    for n in (3, 3.0, "x", None):
        check_filter(mode, (9, 9), "ModeFilter", n)


@pytest.mark.parametrize("name", ["MedianFilter", "MinFilter", "MaxFilter", "ModeFilter"])
def test_palette_with_alpha(name):
    """Bands filtered one by one and put together again leave "PA" with an empty palette."""
    seen = []
    for I, F in ((PIL.Image, PIL.ImageFilter), (turboimg.Image, turboimg.ImageFilter)):
        im = I.frombytes("PA", (31, 17), bytes(i * 7 % 251 for i in range(31 * 17 * 2)))
        im.putpalette(bytes(range(256)) * 3)
        r = im.filter(getattr(F, name)(3))
        merged = I.merge("PA", (I.new("P", (5, 5)), I.new("L", (5, 5))))
        seen.append((r.mode, r.tobytes(), r.getpalette(), merged.getpalette()))
    assert seen[0] == seen[1]
