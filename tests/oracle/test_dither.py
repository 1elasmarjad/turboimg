"""Error diffusion to black and white and to palettes. Every pixel depends on all before it."""
import numpy as np
import PIL.Image as Real
import pytest
import turboimg.Image as Ours
from parity import both, same
from test_convert import compare

# Around the 32-row bands, the 32-step blocks and the 64-pixel lag, then big enough for threads.
SIZES = ((1, 1), (2, 1), (1, 70), (5, 40), (31, 33), (32, 32), (33, 64), (63, 65), (64, 31), (65, 97), (129, 96), (640, 480), (1501, 1003))


@pytest.mark.parametrize("mode", ["L", "RGB", "RGBA", "P"])
@pytest.mark.parametrize("size", SIZES)
def test_bilevel(mode, size):
    for seed in range(3):
        a, b = both(mode, size, seed)
        compare(a, b, lambda im: im.im.convert("1", 3), f"{mode} {size}")


def smooth(mode, size):
    """Gradients keep errors small and visit every grey level."""
    w, h = size
    y, x = np.mgrid[0:h, 0:w]
    a = np.dstack([x * 255 // max(1, w - 1), y * 255 // max(1, h - 1), (x + y) % 256]).astype(np.uint8)
    a = a[..., 0] if mode == "L" else a
    return tuple(m.frombytes(mode, size, a.tobytes()) for m in (Real, Ours))


@pytest.mark.parametrize("mode", ["L", "RGB"])
def test_bilevel_smooth(mode):
    for size in ((300, 200), (2048, 1100)):
        a, b = smooth(mode, size)
        same(a.convert("1"), b.convert("1"), f"{mode} {size}")


def palettes():
    rng = np.random.default_rng(11)
    yield "random 256", rng.integers(0, 256, 768, np.uint8).tobytes()
    yield "random 7", rng.integers(0, 256, 21, np.uint8).tobytes()
    yield "one", b"\x40\x80\xc0"
    yield "repeats", (rng.integers(0, 4, 768, np.uint8) * 64).astype(np.uint8).tobytes()
    yield "grey", bytes(i // 3 for i in range(768))


@pytest.mark.parametrize("target", ["P", "PA"])
@pytest.mark.parametrize("dither", [0, 3])
@pytest.mark.parametrize("mode", ["RGB", "RGBA", "RGBX", "RGBa", "L"])
def test_palette(mode, dither, target):
    for seed, size in enumerate(SIZES):
        a, b = both(mode, size, seed)
        compare(a, b, lambda im: im.im.convert(target, dither), f"{mode} {size} default")
        for name, pal in palettes():
            pa, pb = (m.new("P", (1, 1)) for m in (Real, Ours))
            pa.putpalette(pal), pb.putpalette(pal)
            pa.load(), pb.load()
            x, y = a.im.convert(target, dither, pa.im), b.im.convert(target, dither, pb.im)
            same(a._new(x), b._new(y), f"{mode} {size} {name}")


def test_palette_smooth():
    a, b = smooth("RGB", (2048, 1100))
    pal = np.random.default_rng(1).integers(0, 256, 768, np.uint8).tobytes()
    pa, pb = (m.new("P", (1, 1)) for m in (Real, Ours))
    pa.putpalette(pal), pb.putpalette(pal)
    for d in (0, 3):
        same(a.convert("P", dither=d), b.convert("P", dither=d), f"default {d}")
        same(a.quantize(palette=pa, dither=d), b.quantize(palette=pb, dither=d), f"given {d}")


def test_empty_palette():
    a, b = both("RGB", (3, 3))
    compare(a, b, lambda im: im.im.convert("P", 0, im.im), "no palette")
    pa, pb = (m.new("P", (1, 1)) for m in (Real, Ours))
    assert compare(a, b, lambda im: im.im.convert("P", 0, (pa if im is a else pb).im), "empty") is False
