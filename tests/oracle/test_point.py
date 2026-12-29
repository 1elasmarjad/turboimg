"""`point` with every mode pair and table shape, and `point_transform`."""
import array

import numpy as np
import PIL.Image as Real
import pytest
import turboimg.Image as Ours
from parity import both, words
from test_convert import MODES, SIZES, compare

# Not LA, La or PA: Pillow reads past the end of the table for two-band targets, so their alpha is noise.
TARGETS = (None, "1", "L", "P", "RGB", "RGBA", "RGBX", "CMYK", "YCbCr", "HSV", "LAB", "RGBa", "I", "F")


def luts(n, seed):
    rng = np.random.default_rng(seed)
    yield "random", rng.integers(0, 256, n).tolist()
    yield "clipped", rng.integers(-300, 600, n).tolist()
    yield "identity", [i % 256 for i in range(n)]
    yield "bits", [(i & a) ^ b for a, b in rng.integers(0, 256, (n // 256, 2)).tolist() for i in range(256)]
    yield "nearly bits", [(i & 0xF0) ^ (i == 129) for i in range(n)]
    yield "same", rng.integers(0, 256, 256).tolist() * (n // 256)
    if n == 1024:
        same = rng.integers(0, 256, 256).tolist()
        yield "keep alpha", same * 3 + list(range(256))
        yield "opaque", same * 3 + [255] * 256


@pytest.mark.parametrize("target", TARGETS)
@pytest.mark.parametrize("source", MODES)
def test_every_pair(source, target):
    bands = len(Real.new(target or source, (1, 1)).getbands())
    if source == target and bands == 3:
        pytest.skip("Pillow looks at table entries it never set")
    for seed, size in enumerate(SIZES):
        a, b = both(source, size, seed)
        for what, lut in luts(256 * bands, seed):
            compare(a, b, lambda im: im.im.point(lut, target), f"{source}>{target} {what}")


@pytest.mark.parametrize("lut", [[True] * 256, [1.5] * 256, [2.5, 3.5] * 128, [-1] * 256, [256] * 256, tuple(range(256)), bytes(256),
                                 bytearray(range(256)), range(256), np.arange(256), np.arange(256, dtype=np.uint8), [0] * 255, 5, None, "ab"])
@pytest.mark.parametrize("mode", [None, "L", "I", "F"])
def test_public_tables(lut, mode):
    """`Image.point` rounds a table before it hands it on."""
    a, b = both("L", (5, 5))
    results = []
    for im in (a, b):
        try:
            out = im.point(lut, mode)
            results.append((out.mode, out.tobytes()))
        except Exception as e:  # noqa: BLE001
            results.append((type(e), words(e)))
    assert results[0] == results[1]


def test_i_to_l():
    rng = np.random.default_rng(0)
    for size in SIZES:
        a, b = both("I", size)
        lut = rng.integers(-20, 300, 65536).tolist()
        assert compare(a, b, lambda im: im.im.point(lut, "L"), "I>L")
        compare(a, b, lambda im: im.im.point(lut[:256], "L"), "short")


@pytest.mark.parametrize("lut", [None, 5, "a" * 256, b"\1" * 256, [1.5] * 256, ["x"] * 256, [0] * 255, tuple(range(256)),
                                 bytearray(range(256)), [2**40] * 256, [2**70] * 256, {i: i for i in range(256)}, array.array("i", range(256))])
@pytest.mark.parametrize("mode", [None, "L", "F", "I", "nope"])
def test_odd_tables(lut, mode):
    a, b = both("L", (5, 5))
    compare(a, b, lambda im: im.im.point(lut, mode), str(mode))


@pytest.mark.parametrize("mode", ["I", "F", "I;16", "I;16B", "L", "RGB"])
def test_transform(mode):
    for seed, size in enumerate(SIZES):
        a, b = both(mode, size, seed)
        for args in ((), (1.5,), (0.5, 0.25), (1 / 3, 0.9999999), (30678.337, 0.5), (30678.338, -0.99), (0.1, 3), (-2.7, 1e4), (1e9, 0), (1e300, 1e300), (float("nan"), 1), (0, float("inf")), ("a",)):
            compare(a, b, lambda im: im.im.point_transform(*args), f"{mode} {args}")


def test_identity_shares_pixels():
    im = Ours.new("RGB", (9, 9), (1, 2, 3))
    assert im.point(list(range(256)) * 3).im.rptr == im.im.rptr
