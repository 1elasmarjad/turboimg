"""Histograms, entropy, boxes, projections, extrema and colour counts against Pillow."""
import math

import numpy as np
import PIL.Image
import pytest
import turboimg.Image
from parity import both, MODES, SIZES, words
from test_chops import outcome

SEEDS = (0, 1, 2)
EIGHT = tuple(m for m in MODES if m not in ("I", "F", "I;16"))


def ask(fn):
    """A result or its error, with NaN and the sign of zero visible."""
    try:
        return repr(fn())
    except Exception as e:  # noqa: BLE001
        return type(e), words(e)


def make(mode, a):
    h, w = a.shape[:2]
    return tuple(P.Image.frombytes(mode, (w, h), a.tobytes()) for P in (PIL, turboimg))


@pytest.mark.parametrize("mode", MODES)
def test_histogram_and_entropy(mode):
    for size in SIZES + ((0, 5), (5, 0)):
        for seed in SEEDS:
            a, b = both(mode, size, seed) if 0 not in size else [P.Image.new(mode, size) for P in (PIL, turboimg)]
            for name in ("histogram", "entropy"):
                x, y = ask(lambda: getattr(a, name)()), ask(lambda: getattr(b, name)())
                assert x == y, (name, size, seed)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("mask_mode", ["1", "L", "RGB"])
def test_masked(mode, mask_mode):
    for size in SIZES:
        for seed in SEEDS:
            a, b = both(mode, size, seed)
            m, n = both(mask_mode, size, seed + 1)
            for name in ("histogram", "entropy"):
                assert ask(lambda: getattr(a, name)(m)) == ask(lambda: getattr(b, name)(n)), (name, size, seed)
    (a, b), (m, n) = both(mode, (9, 9)), both("L", (9, 8))
    assert ask(lambda: a.histogram(m)) == ask(lambda: b.histogram(n))


@pytest.mark.parametrize("mode", ["I", "F"])
def test_ranges(mode):
    ranges = ((0, 100), (-50, 50), (100, 0), (5, 5), (0, 1), (-(2**31), 2**31 - 1), (0.5, 20), (0, 2**31), (1,), [0, 5], "ab",
              (float("nan"), 1), (0, float("inf")), (float("-inf"), 0), (0, 1e-45), (-3, -1))
    for size in SIZES:
        a, b = both(mode, size)
        for r in ranges:
            assert ask(lambda: a.histogram(extrema=r)) == ask(lambda: b.histogram(extrema=r)), (size, r)


def test_float_specials():
    rng = np.random.default_rng(2)
    odd = np.array([np.nan, np.inf, -np.inf, 0.0, -0.0, 1e-45, 3e38, -3e38], "<f4")
    for i in range(80):
        a = rng.normal(0, 3, (7, 37)).astype("<f4") if i % 2 else np.abs(rng.normal(0, 3, (7, 37))).astype("<f4")
        hit = rng.random(a.shape) < rng.choice([0.02, 0.3, 1.0])
        a = np.where(hit, rng.choice(odd[: 1 + i % 8] if i % 3 else odd[3:5], a.shape), a).astype("<f4")
        x, y = make("F", a)
        assert ask(x.getextrema) == ask(y.getextrema), i
        assert ask(lambda: x.histogram(extrema=(-2.0, 2.0))) == ask(lambda: y.histogram(extrema=(-2.0, 2.0))), i


@pytest.mark.parametrize("mode", MODES + ("I;16B",))
def test_extrema(mode):
    for size in SIZES + ((0, 5), (5, 0)):
        for seed in SEEDS:
            if 0 in size or mode == "I;16B":
                a, b = (P.Image.new(mode, size) for P in (PIL, turboimg))
            else:
                a, b = both(mode, size, seed)
            assert ask(a.getextrema) == ask(b.getextrema), (size, seed)
            assert ask(a.im.getextrema) == ask(b.im.getextrema), (size, seed)


def test_extrema_values():
    rng = np.random.default_rng(4)
    for w, h in ((5, 3), (64, 9), (700, 500)):
        for lo, hi in ((0, 256), (3, 9), (100, 101), (0, 1), (255, 256)):
            a = rng.integers(lo, hi, (h, w, 4), np.uint8)
            for mode, view in (("RGBA", a), ("RGB", a[..., :3]), ("L", a[..., 0]), ("LA", a[..., :2])):
                x, y = make(mode, view)
                assert x.getextrema() == y.getextrema(), (mode, w, lo)
        a = rng.integers(-(2**31), 2**31, (h, w), np.int32)
        for mode, view in (("I", a), ("I", a // 2**20 - 7), ("I;16", (a & 0xFFFF).astype("<u2"))):
            x, y = make(mode, view)
            assert x.getextrema() == y.getextrema(), (mode, w)


@pytest.mark.parametrize("mode", MODES)
def test_bbox_and_projection(mode):
    rng = np.random.default_rng(8)
    dtype, bands = {"I": ("<i4", 1), "F": ("<f4", 1), "I;16": ("<u2", 1), "1": ("u1", 1)}.get(mode, ("u1", 0))
    bands = bands or len(PIL.Image.new(mode, (1, 1)).getbands())
    for w, h in ((1, 1), (5, 4), (33, 9), (131, 70), (300, 200), (1100, 700)):
        for k in range(14):
            a = np.zeros((h, w, bands), dtype)
            for _ in range(k // 2):  # a few lit pixels, or one lit block
                y, x = rng.integers(0, h), rng.integers(0, w)
                if k % 2:
                    a[y, x, rng.integers(0, bands)] = 1
                else:
                    a[y : y + h // 3, x : x + w // 3] = 7
            if mode == "1":
                a = np.packbits(a[..., 0] != 0, axis=1)
                x, y = (P.Image.frombytes("1", (w, h), a.tobytes()) for P in (PIL, turboimg))
            else:
                x, y = make(mode, a)
            assert x.getbbox() == y.getbbox(), (w, h, k)
            assert x.getbbox(alpha_only=False) == y.getbbox(alpha_only=False), (w, h, k)
            assert x.getprojection() == y.getprojection(), (w, h, k)


@pytest.mark.parametrize("mode", ["L", "RGB", "RGBA", "LA", "F", "I;16"])
def test_projection_of_sparse_pictures(mode):
    """Columns fill up in patches, so rows are read around the ones already known."""
    rng = np.random.default_rng(12)
    dtype, bands = {"F": ("<f4", 1), "I;16": ("<u2", 1)}.get(mode, ("u1", len(PIL.Image.new(mode, (1, 1)).getbands())))
    for w, h in ((40, 60), (333, 250), (1300, 900)):
        for density in (0.5, 0.05, 0.002):
            for left, right in ((0, w), (w // 3, w - w // 5), (w // 2, w // 2 + 3)):
                a = np.zeros((h, w, bands), dtype)
                hit = rng.random((h, right - left)) < density
                a[:, left:right, rng.integers(0, bands)] = hit * 9
                a[rng.integers(0, h, h // 6)] = 0
                a[rng.integers(0, h), rng.integers(0, w)] = 1
                x, y = make(mode, a)
                assert x.getprojection() == y.getprojection(), (w, h, density, left)


def test_bbox_empty():
    for mode in MODES:
        for size in ((0, 0), (0, 3), (3, 0)):
            a, b = (P.Image.new(mode, size) for P in (PIL, turboimg))
            assert a.getbbox() == b.getbbox()
            assert a.getprojection() == b.getprojection()


@pytest.mark.parametrize("mode", MODES)
def test_getcolors(mode):
    for size in SIZES:
        for seed in SEEDS:
            a, b = both(mode, size, seed)
            for limit in (0, 1, 3, 4, 256, 5000, size[0] * size[1], 1 << 20):
                assert ask(lambda: a.getcolors(limit)) == ask(lambda: b.getcolors(limit)), (size, seed, limit)


def test_getcolors_few_colors_many_pixels():
    rng = np.random.default_rng(6)
    for colors in (1, 2, 3, 7, 200, 256, 257, 3000):
        palette = rng.integers(0, 256, (colors, 3), np.uint8)
        for a in (palette[rng.integers(0, colors, (600, 500))], palette[(np.mgrid[0:600, 0:500][0] * colors // 600)]):
            x, y = make("RGB", a)
            for limit in (colors - 1, colors, 256, 4096):
                assert ask(lambda: x.getcolors(limit)) == ask(lambda: y.getcolors(limit)), (colors, limit)


def test_getcolors_many():
    """Tens of thousands of colours. In a table that is just long enough most of them move on from their first slot."""
    rng = np.random.default_rng(9)
    for mode, dtype, bands in (("RGB", "u1", 3), ("RGBA", "u1", 4), ("CMYK", "u1", 4), ("I", "<i4", 1), ("F", "<f4", 1)):
        for w, h in ((128, 128), (500, 401)):
            if dtype == "u1":
                pictures = [rng.integers(0, 256, (h, w, bands), np.uint8), rng.integers(0, 40, (h, w, bands), np.uint8) * 6]
                if bands == 4:  # the same low bits everywhere
                    pictures.append(rng.integers(0, 256, (h, w, bands), np.uint8) & np.array([3, 1, 0, 255], np.uint8))
                pictures.append(pictures[0].copy())
                pictures[-1][: h // 2] = 77  # looks simple at the top
            else:
                pictures = [rng.integers(-(2**31), 2**31, (h, w)), rng.integers(0, 90_000, (h, w)), rng.integers(0, 60_000, (h, w)) << 8]
                pictures = [p.astype(dtype) for p in pictures]
            for a in pictures:
                x, y = make(mode, a)
                n = len(x.getcolors(1 << 20))
                for limit in (n - 1, n, n + 1, 16384, 20_000, 65_535, 1 << 20, 1 << 24):
                    assert ask(lambda: x.getcolors(limit)) == ask(lambda: y.getcolors(limit)), (mode, w, limit)


def test_getcolors_errors():
    a, b = both("RGB", (4, 3))
    for bad in (1.5, "x", 2**31, 1 << 30, 2**31 - 1, -(2**31) - 1):
        assert ask(lambda: a.getcolors(bad)) == ask(lambda: b.getcolors(bad)), bad
    a, b = both("L", (4, 3))
    assert ask(lambda: a.im.getcolors(5)) == ask(lambda: b.im.getcolors(5))


def test_entropy_to_the_last_bit():
    """Many histograms, against the same sum over the C library's own `log`."""
    import ctypes

    from turboimg._core.native import lib

    rng = np.random.default_rng(8)
    out = ctypes.c_double()
    for i in range(6000):
        n = int(rng.integers(1, 1025))
        counts = (rng.integers(0, 2**32, n, "u8") >> rng.integers(0, 33, n if i % 2 else 1).astype("u8")).astype("u4")
        if i % 3 == 0:  # one value holds nearly everything
            counts[:] = counts % 50
            counts[rng.integers(n)] = 10 ** int(rng.integers(1, 9))
        total = float(int(counts.sum(dtype="u8")))
        if not total:
            continue
        want = 0.0
        for c in counts.tolist():
            if c:
                p = c / total
                want += p * math.log(p) * 1.4426950408889634
        assert lib.ti_entropy(counts.ctypes.data, n, ctypes.byref(out), 1) == 1
        assert out.value == -want, i
