"""Every channel operation over every pair of bytes, then over real shapes, modes and errors."""
import numpy as np
import PIL.Image
import PIL.ImageChops
import pytest
import turboimg.Image
import turboimg.ImageChops
from parity import both, same, SIZES, words

PLAIN = ("lighter", "darker", "difference", "multiply", "screen", "add_modulo", "subtract_modulo",
         "soft_light", "hard_light", "overlay")
SCALES = ((1.0, 0), (1.0, 7), (1.0, -100), (2.0, 0), (2.0, 128), (0.5, -3), (0.3, 1), (-1.5, 200), (3.7, -20),
          (0.0, 0), (0.0, 5), (1e-39, 0), (1e30, 12), (float("inf"), 9), (float("nan"), 9), (1.0, 2**31 - 1),
          (1.0, -(2**31)), (1.0, 1025), (1e-7, -5), (1.0000001, 0))


def pairs(P):
    """Two 256x256 images that hold every (a, b) pair once."""
    y, x = np.mgrid[0:256, 0:256].astype(np.uint8)
    return P.Image.frombytes("L", (256, 256), y.tobytes()), P.Image.frombytes("L", (256, 256), x.tobytes())


@pytest.mark.parametrize("op", PLAIN)
def test_every_pair(op):
    same(getattr(PIL.ImageChops, op)(*pairs(PIL)), getattr(turboimg.ImageChops, op)(*pairs(turboimg)), op)


@pytest.mark.parametrize("scale,offset", SCALES)
@pytest.mark.parametrize("op", ["add", "subtract"])
def test_every_pair_scaled(op, scale, offset):
    a = getattr(PIL.ImageChops, op)(*pairs(PIL), scale, offset)
    same(a, getattr(turboimg.ImageChops, op)(*pairs(turboimg), scale, offset), op)


@pytest.mark.parametrize("op", ["add", "subtract"])
def test_random_scales(op):
    rng = np.random.default_rng(3)
    pil, ours = pairs(PIL), pairs(turboimg)
    for _ in range(60):
        scale, offset = float(rng.normal(0, 3)), int(rng.integers(-400, 400))
        same(getattr(PIL.ImageChops, op)(*pil, scale, offset), getattr(turboimg.ImageChops, op)(*ours, scale, offset),
             f"{op} {scale} {offset}")


@pytest.mark.parametrize("op", ["logical_and", "logical_or", "logical_xor"])
@pytest.mark.parametrize("size", SIZES)
def test_logical(op, size):
    a, x = both("1", size)
    b, y = both("1", size, 1)
    same(getattr(PIL.ImageChops, op)(a, b), getattr(turboimg.ImageChops, op)(x, y), op)


@pytest.mark.parametrize("mode", ["1", "L", "P", "LA", "RGB", "RGBA", "CMYK", "YCbCr"])
@pytest.mark.parametrize("op", PLAIN + ("add", "subtract"))
def test_modes(op, mode):
    for size in SIZES:
        a, x = both(mode, size)
        b, y = both(mode, size, 1)
        same(getattr(PIL.ImageChops, op)(a, b), getattr(turboimg.ImageChops, op)(x, y), op)


@pytest.mark.parametrize("op", PLAIN + ("add", "subtract"))
def test_sizes_differ(op):
    for s, t in (((301, 199), (130, 250)), ((33, 31), (64, 7)), ((5, 5), (0, 3)), ((800, 600), (799, 600))):
        a, x = both("RGB", s)
        b, y = both("RGB", t, 1)
        same(getattr(PIL.ImageChops, op)(a, b), getattr(turboimg.ImageChops, op)(x, y), op)
        same(getattr(PIL.ImageChops, op)(b, a), getattr(turboimg.ImageChops, op)(y, x), op)


def outcome(fn):
    try:
        return fn().tobytes()
    except Exception as e:  # noqa: BLE001
        return type(e), words(e)


@pytest.mark.parametrize("pair", [("I", "I"), ("L", "RGB"), ("L", "F"), ("RGB", "RGBA"), ("L", "1"), ("I;16", "L")])
def test_errors(pair):
    (a, x), (b, y) = both(pair[0], (4, 3)), both(pair[1], (4, 3), 1)
    for op in PLAIN + ("add", "logical_and", "logical_xor"):
        assert outcome(lambda: getattr(PIL.ImageChops, op)(a, b)) == outcome(lambda: getattr(turboimg.ImageChops, op)(x, y)), op


def test_bad_arguments():
    (a, x), (b, y) = both("L", (4, 3)), both("L", (4, 3), 1)
    for args in ((1, 2), ("1.0", 0), (1.0, 2.5), (1.0, 2**31), (1.0, -(2**31) - 1), (None, 0)):
        assert outcome(lambda: a.im and PIL.ImageChops.add(a, b, *args)) == outcome(lambda: turboimg.ImageChops.add(x, y, *args)), args
