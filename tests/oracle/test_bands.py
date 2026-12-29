"""Splitting and joining bands, and outputs too large for the cache, which take other loops."""
import PIL.Image as Real
import PIL.ImageOps as RealOps
import pytest
import turboimg.Image as Ours
import turboimg.ImageOps as OurOps
from parity import SIZES, both, same

EDGES = (*SIZES, (31, 1), (32, 1), (33, 1), (63, 3), (4096, 1), (4097, 1), (4095, 3), (256, 256), (1920, 1080))


@pytest.mark.parametrize("mode", ["LA", "La", "PA", "RGB", "YCbCr", "HSV", "LAB", "RGBA", "RGBX", "RGBa", "CMYK"])
def test_split_and_merge(mode):
    for seed, size in enumerate(EDGES):
        a, b = both(mode, size, seed)
        x, y = a.split(), b.split()
        assert len(x) == len(y)
        for i, (p, q) in enumerate(zip(x, y)):
            same(p, q, f"{size} band {i}")
            same(p, b.getchannel(i), f"{size} getchannel {i}")
        if mode != "PA":  # merge has no palette to give
            same(Real.merge(mode, x), Ours.merge(mode, y), str(size))
            same(Real.merge(mode, x[::-1]), Ours.merge(mode, y[::-1]), f"{size} reversed")


# 36 MB of four-byte pixels, and an odd width so that chunks end anywhere.
HUGE = (4001, 2251)


@pytest.mark.parametrize("source, target", [("L", "RGB"), ("L", "F"), ("RGB", "RGBA"), ("RGBA", "RGBa"), ("RGB", "YCbCr"), ("I;16", "I")])
def test_large_convert(source, target):
    a, b = both(source, HUGE)
    same(a.convert(target), b.convert(target))


def test_large_bands():
    for mode in ("LA", "RGB", "CMYK"):
        a, b = both(mode, HUGE)
        x, y = a.split(), b.split()
        for p, q in zip(x, y):
            same(p, q)
        same(Real.merge(mode, x), Ours.merge(mode, y))


def test_large_tables():
    curve = [int((i / 255) ** 0.6 * 255) for i in range(256)]
    a, b = both("RGB", HUGE)
    same(a.point(curve * 3), b.point(curve * 3))
    same(RealOps.invert(a), OurOps.invert(b))
    a, b = both("RGBA", HUGE)
    same(a.point(curve * 4), b.point(curve * 4))
    same(a.point(curve * 3 + list(range(256))), b.point(curve * 3 + list(range(256))))
