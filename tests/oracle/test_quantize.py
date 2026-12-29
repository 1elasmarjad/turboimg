"""Quantization: palettes and indices, entry for entry. Which colour wins a tie decides the output,
so most images here are made to have many ties."""
import numpy as np
import PIL.Image as Real
import pytest
import turboimg.Image as Ours
from parity import both
from test_convert import attempt

COLOURS = (1, 2, 3, 16, 63, 64, 65, 255, 256)
# Around one 32768-pixel chunk, then many chunks.
SIZES = ((1, 1), (3, 1), (7, 5), (64, 64), (256, 128), (217, 151), (257, 128), (640, 480))


def check(a, b, *args):
    """Runs the core's `quantize` on both and compares pixels and palette."""
    what = f"{a.mode} {a.size} {args}"
    x, ex = attempt(lambda: a.im.quantize(*args))
    y, ey = attempt(lambda: b.im.quantize(*args))
    assert ex == ey, what
    if ex is not None:
        return
    pa, pb = (im.getpalette("RGBA", "RGBA") if a.mode == "RGBA" else im.getpalette("RGB", "RGB") for im in (x, y))
    assert pa == pb, f"palette of {what}"
    pa, pb = (np.frombuffer(m.Image()._new(im).tobytes(), np.uint8) for m, im in ((Real, x), (Ours, y)))
    wrong = np.flatnonzero(pa != pb)
    assert not wrong.size, f"{what}: {wrong.size} pixels differ, first at {wrong[0]}: {pa[wrong[0]]} {pb[wrong[0]]}"


def pair(mode, size, array):
    return tuple(m.frombytes(mode, size, array.astype(np.uint8).tobytes()) for m in (Real, Ours))


def images(size, channels=3):
    """Few colours, a lattice full of ties, smooth shading, a flat image, and pure noise."""
    w, h = size
    rng = np.random.default_rng(w * h)
    y, x = np.mgrid[0:h, 0:w]
    yield rng.integers(0, 256, (h, w, channels))
    yield rng.integers(0, 5, (h, w, channels)) * 51
    yield rng.integers(0, 2, (h, w, channels)) * 255
    yield rng.integers(100, 108, (h, w, channels))
    yield np.dstack([x * 255 // max(1, w - 1), y * 255 // max(1, h - 1), (x + y) % 256, (x * 3 + y) % 256][:channels])
    yield np.full((h, w, channels), 77)
    yield np.clip(np.dstack([x * 200 // w, y * 200 // h, (x ^ y) % 200, y * 255 // h][:channels]) + rng.normal(0, 4, (h, w, channels)), 0, 255)


@pytest.mark.parametrize("method", [0, 1, 2])
@pytest.mark.parametrize("size", SIZES)
def test_rgb(method, size):
    for data in images(size):
        a, b = pair("RGB", size, data)
        for colours in COLOURS if size[0] < 640 else (7, 256):
            check(a, b, colours, method)


@pytest.mark.parametrize("size", SIZES)
def test_rgba_octree(size):
    rng = np.random.default_rng(5)
    for data in images(size, 4):
        for clear in (0, 0.01, 0.5, 1):
            data = data.copy()
            data[rng.random(data.shape[:2]) < clear, 3] = 0
            a, b = pair("RGBA", size, data)
            for colours in COLOURS:
                check(a, b, colours, 2)


@pytest.mark.parametrize("method", [0, 1, 2])
@pytest.mark.parametrize("mode", ["L", "P"])
def test_bytes(mode, method):
    rng = np.random.default_rng(9)
    for size in SIZES:
        a, b = both(mode, size, 1)
        if mode == "P":
            # Repeated entries must count as one colour.
            pal = bytes((rng.integers(0, 6, 768) * 50).astype(np.uint8)) if size[0] % 2 else rng.bytes(768)
            a.putpalette(pal), b.putpalette(pal)
            a.load(), b.load()
        for colours in COLOURS:
            for kmeans in (0, 1, 5):
                check(a, b, colours, method, kmeans)


@pytest.mark.parametrize("method", [0, 1])
@pytest.mark.parametrize("kmeans", [1, 2, 100, 10**9, -3])
def test_kmeans(method, kmeans):
    for size in ((5, 5), (64, 64), (200, 150)):
        for data in images(size):
            a, b = pair("RGB", size, data)
            for colours in (2, 20, 256):
                check(a, b, colours, method, kmeans)


@pytest.mark.parametrize("cells", [40, 64, 256])
def test_many_colours(cells):
    """More than 65536 colours, so median cut has to drop one, two and three low bits."""
    rng = np.random.default_rng(cells)
    size = (1200, 1000)
    a, b = pair("RGB", size, rng.integers(0, cells, (1000, 1200, 3)) + (0 if cells == 256 else 90))
    for method in (0, 1, 2):
        check(a, b, 256, method)
    check(a, b, 256, 0, 200000)


@pytest.mark.parametrize("spread", [2, 6, 20, 60])
def test_uneven_many_colours(spread):
    """Lopsided clouds of colours: boxes end up thin, touch the edges of the cube and hold single cells."""
    rng = np.random.default_rng(spread)
    w, h = size = (1100, 900)
    y, x = np.mgrid[0:h, 0:w]
    base = np.stack([255 * x / w, 128 + 127 * np.sin(y / 90), 255 * (x * y) / (w * h)], -1)
    base[:200] = rng.integers(0, 256, 3)
    noise = rng.normal(0, spread, base.shape) * rng.choice([0.1, 1, 3], (h, w, 1))
    a, b = pair("RGB", size, np.clip(base + noise, 0, 255).astype(np.uint8))
    for colours in (1, 2, 3, 17, 100, 255, 256):
        check(a, b, colours, 0)
    check(a, b, 256, 0, 100000)


def test_random():
    rng = np.random.default_rng(3)
    for _ in range(150):
        size = tuple(int(v) for v in rng.integers(1, 220, 2))
        step = int(rng.integers(1, 40))
        lo, hi = sorted(int(v) for v in rng.integers(0, 256 // step + 1, 2))
        a, b = pair("RGB", size, np.minimum(rng.integers(lo, hi + 1, (size[1], size[0], 3)) * step, 255))
        check(a, b, int(rng.integers(1, 257)), int(rng.integers(0, 3)), int(rng.integers(0, 3)))


def test_errors_and_edges():
    for mode in ("1", "L", "P", "RGB", "RGBA", "LA", "CMYK", "I", "F", "HSV", "RGBX"):
        for size in ((0, 0), (0, 3), (4, 4)):
            a, b = Real.new(mode, size), Ours.new(mode, size)
            for args in ((), (0,), (257,), (256, 0), (256, 1), (256, 2), (256, 3), (256, 4), (256, -1), (-1, 9)):
                check(a, b, *args)


def test_other_images_stay_whole():
    a, b = both("RGB", (90, 80), 4)
    before = b.tobytes()
    b.im.quantize(9)
    assert b.tobytes() == before == a.tobytes()
