"""3x3 and 5x5 convolution against Pillow's Filter.c."""
import random

import PIL.ImageFilter
import pytest
import turboimg.ImageFilter
from parity import SIZES
from test_blur import check

MODES = ("1", "L", "I", "I;16", "I;16B", "LA", "La", "PA", "RGB", "RGBA", "RGBX", "RGBa", "CMYK", "YCbCr", "LAB", "HSV")
BUILTIN = ("BLUR", "CONTOUR", "DETAIL", "EDGE_ENHANCE", "EDGE_ENHANCE_MORE", "EMBOSS", "FIND_EDGES", "SHARPEN", "SMOOTH",
           "SMOOTH_MORE")
SHAPES = SIZES + ((3, 3), (4, 3), (5, 5), (6, 5), (5, 40), (40, 5), (9, 9), (10, 8), (11, 8), (12, 8), (36, 7), (1201, 9))


@pytest.mark.parametrize("name", BUILTIN)
def test_builtin(name):
    args = getattr(PIL.ImageFilter, name).filterargs
    assert args == getattr(turboimg.ImageFilter, name).filterargs
    for i, size in enumerate(SHAPES):
        for mode in MODES:
            check(mode, size, "filter", *args, seed=i)


def weights(rng, n):
    kind = rng.randrange(6)
    if kind == 0:
        return [rng.uniform(-2, 2) for _ in range(n)]
    if kind == 1:
        return [rng.randint(-3, 9) for _ in range(n)]
    if kind == 2:
        return [rng.choice((0, 0, 1, 1, -1, 0.5)) for _ in range(n)]
    if kind == 3:
        return [rng.randint(-128, 128) / 64 for _ in range(n)]
    if kind == 4:
        return [rng.choice((0, 0, 0, 1000.25, -1e6, 3e-5)) for _ in range(n)]
    return [rng.randint(-40, 40) for _ in range(n)]


@pytest.mark.parametrize("seed", range(8))
def test_random(seed):
    rng = random.Random(seed)
    for i in range(120):
        n = rng.choice((3, 5))
        size = rng.randint(n, 90), rng.randint(n, 30)
        k = weights(rng, n * n)
        scale = rng.choice((1, 2, 3, 7, 16, 100, 0.25, 0.1, -4, rng.uniform(0.1, 50), sum(k) or 1))
        offset = rng.choice((0, 0, 128, 0.5, -0.5, 0.3, -20, 1000, 0.25))
        check(rng.choice(MODES), size, "filter", (n, n), scale, offset, k, seed=i)


def test_sixteen_bit_edge():
    """Sums right at and just past what 16-bit lanes hold, where the integer path has to stop."""
    for a in (127, 128, 129):
        for sign in (1, -1):
            for offset in (0, 127, 128, 254, 255, 256, 400):
                k = [0] * 9
                k[4], k[0] = sign * a, 0
                check("L", (70, 9), "filter", (3, 3), 1, sign * offset, k, seed=1)
                k[0] = 1
                check("RGB", (70, 9), "filter", (3, 3), 4, sign * offset, k, seed=1)


@pytest.mark.parametrize("bad", (float("inf"), float("-inf"), float("nan"), 1e39, 1e-45))
def test_strange_weights(bad):
    for mode in ("L", "RGB", "LA", "I", "I;16"):
        for at in (0, 4, 8):
            k = [1.0] * 9
            k[at] = bad
            check(mode, (40, 9), "filter", (3, 3), 9, 0, k, seed=1)
            check(mode, (40, 9), "filter", (3, 3), bad, 0, [1.0] * 9, seed=1)
            check(mode, (40, 9), "filter", (3, 3), 0, 0, [1.0] * 9, seed=1)
            check(mode, (40, 9), "filter", (3, 3), 1, bad, [1.0] * 9, seed=1)


@pytest.mark.parametrize("n", (3, 5))
@pytest.mark.parametrize("divisor", (2, 3, 6, 7, 9, 10, 12, 25, 35, 49, 98, 100, 255, 1000, 4095, 4096))
def test_whole_ratios(n, divisor):
    """Whole weights over a whole divisor. Even divisors give ties, which `f32` errors decide in Pillow."""
    rng = random.Random(divisor * n)
    room = 32767 // 255
    for i in range(24):
        k = [0] * (n * n)
        for _ in range(rng.choice((4, room // 2, room))):
            k[rng.randrange(n * n)] += rng.choice((1, 1, 1, -1))
        if i % 3 == 0:  # equal rows that are mirror images, as in a blur
            k = [k[min(j, n - 1 - j)] // n for j in range(n)] * n
        offset = rng.choice((0, 0, 1, -1, 3, 32767 // divisor // 2))
        size = rng.choice((n + 7, 31, 32, 33, 35, 36, 40, 67, 130, 513, 530)), rng.randint(n, 20)
        for mode in ("L", "RGB", "LA", "CMYK"):
            check(mode, size, "filter", (n, n), divisor, offset, k, seed=i)


def test_threaded_sizes():
    for mode in ("L", "RGB", "RGBA", "I;16", "I"):
        for name in ("SHARPEN", "SMOOTH_MORE", "BLUR", "DETAIL"):
            check(mode, (1920, 1080), "filter", *getattr(PIL.ImageFilter, name).filterargs)


@pytest.mark.parametrize("mode", ("L", "F", "P", "RGB", "I"))
def test_errors(mode):
    k9, k25 = [1] * 9, [1] * 25
    for size in ((7, 6), (2, 9), (9, 4), (0, 4)):
        for args in (((3, 3), 1, 0, [1] * 8), ((3, 3), 1, 0, k25), ((4, 4), 1, 0, [1] * 16), ((1, 1), 1, 0, [1]),
                     ((3, 5), 1, 0, [1] * 15), ((1, 9), 1, 0, k9), ((3, 3), 1, 0, 5), ((3, 3), 1, 0, tuple(k9)),
                     ((3, 3), 1, 0, "abcdefghi"), ((3, 3), "x", 0, k9), ((3, 3), 1, None, k9), ((3, 3, 3), 1, 0, k9),
                     (3, 1, 0, k9), ((3.0, 3), 1, 0, k9), ((-3, -3), 1, 0, k9), ((0, 0), 1, 0, []),
                     ((3, 3), 1, 0, set(range(9))), ((3, 3), 1, 0, dict(enumerate(k9))), ((3, 3), 1, 0, [None] * 9),
                     ((3, 3), 1, 0, range(9))):
            check(mode, size, "filter", *args)
