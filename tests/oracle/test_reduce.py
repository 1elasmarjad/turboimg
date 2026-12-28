"""`im.reduce` for every mode, factor and box, against Pillow."""
import numpy as np
import PIL.Image
import pytest
import turboimg.Image
from parity import both, same, words

MODES = ["L", "I", "F", "LA", "La", "RGB", "RGBA", "RGBX", "RGBa", "CMYK", "YCbCr", "LAB", "HSV"]
RNG = np.random.default_rng(6)


def check(mode, size, factor, box=None, seed=0):
    a, b = both(mode, size, seed)
    same(a.reduce(factor, box), b.reduce(factor, box), f"{size} by {factor} box={box}")


@pytest.mark.parametrize("mode", MODES)
def test_factors(mode):
    for xs in (1, 2, 3, 4, 5, 6, 7, 8, 9, 16, 17, 33, 150):
        for ys in (1, 2, 3, 4, 5, 8, 11, 140):
            check(mode, (131, 97), (xs, ys), seed=xs + ys)


@pytest.mark.parametrize("mode", MODES)
def test_exact(mode):
    """No partial boxes, so the last vector load ends at the last byte of the image."""
    for f in (2, 3, 4, 5, 6, 7, 8, 12, 16, 20):
        for n in (1, 2, 3, 5, 8, 9, 17):
            check(mode, (f * n, f * 2), f, seed=f)


@pytest.mark.parametrize("mode", MODES)
def test_random_boxes(mode):
    for i in range(60):
        size = tuple(int(v) for v in RNG.integers(1, 300, 2))
        x0, y0 = (int(RNG.integers(0, n)) for n in size)
        box = (x0, y0, int(RNG.integers(x0 + 1, size[0] + 1)), int(RNG.integers(y0 + 1, size[1] + 1)))
        factor = tuple(int(v) for v in np.exp(RNG.uniform(0, 3.5, 2)))
        check(mode, size, factor, box, seed=i)


@pytest.mark.parametrize("mode", ["L", "RGB", "LA", "RGBA", "I", "F"])
@pytest.mark.parametrize("factor", [2, 3, 4, 5, 8, (3, 2), (1, 2), (2, 1), 16, 500])
def test_large(mode, factor):
    check(mode, (1601, 1203), factor)


def test_extremes():
    data = np.array([2**31 - 1, -(2**31), 2**30, 2**31 - 1] * 64, "<i4").tobytes()
    for f in (2, 3, (1, 2), (4, 1)):
        a, b = (m.frombytes("I", (16, 16), data) for m in (PIL.Image, turboimg.Image))
        same(a.reduce(f), b.reduce(f), f"I by {f}")


@pytest.mark.parametrize("mode", ["L", "P", "1", "I;16"])
@pytest.mark.parametrize("args", [
    ((0, 1),), ((2, -1),), ((2, 2), (-1, 0, 5, 5)), ((2, 2), (0, 0, 21, 5)), ((2, 2), (5, 5, 5, 9)), ((2, 2),), ((2.5, 2),), ((1, 1),),
])
def test_errors(mode, args):
    a, b = both(mode, (20, 20))
    results = []
    for im in (a.im, b.im):
        try:
            results.append(im.reduce(*args).size)
        except Exception as e:  # noqa: BLE001
            results.append((type(e), words(e)))
    assert results[0] == results[1]
