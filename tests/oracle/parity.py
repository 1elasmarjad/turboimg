"""Compares turboimg with the installed Pillow, byte for byte, in one process."""
from __future__ import annotations

import sys

import numpy as np
import PIL.Image as RealImage
import turboimg.Image as OurImage

MODES = ("1", "L", "P", "I", "F", "I;16", "LA", "PA", "La", "RGB", "RGBA", "RGBX", "RGBa", "CMYK", "YCbCr", "LAB", "HSV")
SIZES = ((1, 1), (3, 2), (7, 5), (17, 9), (33, 31), (64, 64), (130, 67), (301, 199), (800, 600))
_BPP = {"1": 0, "L": 1, "P": 1, "I": 4, "F": 4, "I;16": 2, "LA": 2, "PA": 2, "La": 2, "RGB": 3, "YCbCr": 3, "LAB": 3, "HSV": 3}


def raster(mode: str, size, seed: int = 0) -> bytes:
    """Random pixels. Alternate seeds give flat areas and extremes, which take other code paths."""
    w, h = size
    rng = np.random.default_rng([seed, w, h])
    if mode == "F":
        return (rng.normal(100, 200, (h, w)).astype("<f4")).tobytes()
    if mode == "I":
        return (rng.integers(-70000, 70000, (h, w)).astype("<i4")).tobytes()
    n = (w + 7) // 8 if mode == "1" else w * _BPP.get(mode, 4)
    a = rng.integers(0, 256, (h, n), np.uint8)
    if seed % 3 == 1:
        a = np.where(rng.random((h, n)) < 0.5, 0, 255).astype(np.uint8)
    elif seed % 3 == 2:
        a[:] = a[: h // 4 + 1].repeat(4, 0)[:h] // 64 * 64
    return a.tobytes()


_REFERENCE = sys.version_info[:2] == (3, 14) and sys.platform != "win32"


def words(e: BaseException) -> str:
    """An error's text, to compare. CPython writes the TypeErrors and OverflowErrors about arguments
    itself, and its words change between versions and on Windows. Ours are those of 3.14 on Unix;
    elsewhere only the type of such an error has to agree."""
    return str(e) if _REFERENCE or not isinstance(e, (TypeError, OverflowError)) else ""


def both(mode: str, size, seed: int = 0):
    """The same image in Pillow and in turboimg."""
    data = raster(mode, size, seed)
    a, b = RealImage.frombytes(mode, size, data), OurImage.frombytes(mode, size, data)
    if mode in ("P", "PA"):
        pal = np.random.default_rng(seed).integers(0, 256, 768, np.uint8).tobytes()
        a.putpalette(pal)
        b.putpalette(pal)
    return a, b


def same(a, b, what: str = "") -> None:
    """Fails with the first differing pixel."""
    assert (a.mode, a.size) == (b.mode, b.size), what
    x, y = a.tobytes(), b.tobytes()
    if x != y:
        i = next(i for i, (p, q) in enumerate(zip(x, y)) if p != q)
        n = sum(p != q for p, q in zip(x, y))
        row = max(1, len(x) // max(1, a.size[1]))
        raise AssertionError(
            f"{what or 'pixels'} {a.mode} {a.size}: {n}/{len(x)} bytes differ, first at row {i // row} "
            f"byte {i % row}: Pillow {x[i]} ours {y[i]}")
    if a.mode in ("P", "PA"):
        assert a.getpalette() == b.getpalette(), f"{what} palette"
