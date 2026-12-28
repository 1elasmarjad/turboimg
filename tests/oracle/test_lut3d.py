"""3D colour tables: every mode pair, size, channel count and float width Pillow takes."""
import array

import numpy as np
import PIL.Image as Real
import pytest
import turboimg.Image as Ours
from parity import both
from test_convert import compare, cube

SIZES = ((1, 1), (7, 3), (8, 2), (33, 31), (301, 199))


def table(seed, n, wide=False):
    rng = np.random.default_rng(seed)
    return rng.normal(0.5, 1.5, n) if wide else rng.random(n)


@pytest.mark.parametrize("grid", [(2, 2, 2), (17, 17, 17), (33, 33, 33), (65, 3, 9), (2, 65, 5)])
@pytest.mark.parametrize("channels", [3, 4])
@pytest.mark.parametrize("modes", [("RGB", "RGB"), ("RGBA", "RGBA"), ("RGB", "RGBA"), ("RGBA", "RGB"), ("RGB", "CMYK"),
                                   ("CMYK", "RGBX"), ("HSV", "HSV"), ("L", "RGB"), ("RGB", "L"), ("RGB", "I"), ("LA", "RGB")])
def test_tables(modes, channels, grid):
    n = channels * grid[0] * grid[1] * grid[2]
    for seed, size in enumerate(SIZES):
        t = table(seed, n, seed % 2)
        a, b = both(modes[0], size, seed)
        for data in (t.astype("f4"), t.astype("f8"), t.astype("f2"), array.array("f", t.tolist())):
            compare(a, b, lambda im: im.im.color_lut_3d(modes[1], 2, channels, grid, data), f"{modes} {size}")
    compare(a, b, lambda im: im.im.color_lut_3d(modes[1], 2, channels, grid, t.tolist()), "list")


def test_all_colours():
    a, b = cube("RGB")
    t = table(1, 3 * 5 * 6 * 7).astype("f4")
    assert compare(a, b, lambda im: im.im.color_lut_3d("RGB", 2, 3, (5, 6, 7), t), "cube")


def test_extremes():
    a, b = both("RGBA", (64, 64))
    for v in (np.nan, np.inf, -np.inf, 1e30, -2.1, 2.007, -2.0078, 6e-8, -6e-8, 0.99999):
        for kind in ("f2", "f4", "f8"):
            t = np.full(4 * 8, v).astype(kind)
            t[::3] = 0.3
            compare(a, b, lambda im: im.im.color_lut_3d("RGBA", 2, 4, (2, 2, 2), t), f"{v} {kind}")


@pytest.mark.parametrize("args", [
    ("RGB", 1, 3, (2, 2, 2), [0.0] * 24), ("RGB", 2, 5, (2, 2, 2), [0.0] * 40), ("RGB", 2, 2, (2, 2, 2), [0.0] * 16),
    ("RGB", 2, 3, (1, 2, 2), [0.0] * 12), ("RGB", 2, 3, (2, 66, 2), [0.0] * 792), ("RGB", 2, 3, (2, 2, 2), [0.0] * 23),
    ("RGB", 2, 3, (2, 2, 2), 5), ("RGB", 2, 3, (2, 2, 2), ["x"] * 24), ("nope", 2, 3, (2, 2, 2), [0.0] * 24),
    ("RGB", 2, 3, (2, 2, 2), b"\0" * 24), ("RGB", 2, 3, (2, 2, 2), np.zeros(24, "i4")), ("RGB", 2, 3, (2, 2, 2), np.zeros((8, 3), "f4")),
])
def test_errors(args):
    a, b = both("RGB", (5, 5))
    compare(a, b, lambda im: im.im.color_lut_3d(*args), str(args[:4]))


def test_rounding():
    """Single-precision products next to a half, where adding 0.5 in single precision goes wrong."""
    steps = np.arange(-40000, 40000)
    values = ((steps + 0.5) / 16320).astype(np.float32)
    near = np.concatenate([values, np.nextafter(values, np.float32(9)), np.nextafter(values, np.float32(-9))])
    near = np.concatenate([near, np.float32([1e-30, -1e-30, 2.0077512, 2.0077515, -2.0078123, -2.0078125, -2.0078128])])
    n = 33 ** 3 * 4
    a, b = both("RGBA", (40, 40), 3)
    for i in range(0, len(near), n):
        t = np.resize(near[i:i + n], n)
        compare(a, b, lambda im: im.im.color_lut_3d("RGBA", 2, 4, (33, 33, 33), t), f"values from {i}")


def test_lists_are_not_confused():
    """The last list is remembered; one that changed in place must count as new."""
    a, b = both("RGB", (30, 20))
    table = [((i * 7) % 11) / 10 for i in range(5 ** 3 * 3)]
    for change in (0, 100, 374):
        table[change] = 0.123
        for _ in range(2):
            compare(a, b, lambda im: im.im.color_lut_3d("RGB", 2, 3, (5, 5, 5), table), f"entry {change}")
