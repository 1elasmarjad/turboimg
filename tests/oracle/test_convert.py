"""Every conversion Pillow's core knows, called on the core so `Image.convert` can't take a shortcut."""
import numpy as np
import PIL.Image as Real
import pytest
import turboimg.Image as Ours
from parity import both, same, words

MODES = ("1", "L", "P", "PA", "I", "F", "I;16", "I;16L", "I;16B", "I;16N", "LA", "La", "RGB", "RGBA", "RGBX", "RGBa",
         "CMYK", "YCbCr", "LAB", "HSV")
SIZES = ((1, 1), (3, 2), (31, 3), (33, 31), (64, 64), (301, 199))


def attempt(f):
    try:
        return f(), None
    except Exception as e:  # noqa: BLE001
        return None, (type(e), words(e))


def compare(a, b, f, what=""):
    """Runs `f(image)`, a core call, on both and compares pixels or the error."""
    x, ex = attempt(lambda: f(a))
    y, ey = attempt(lambda: f(b))
    assert ex == ey, what
    if ex is None:
        same(a._new(x), b._new(y), what)
        assert (x.mode, x.size) == (y.mode, y.size)
    return ex is None


@pytest.mark.parametrize("target", MODES + ("nope",))
@pytest.mark.parametrize("source", MODES)
def test_every_pair(source, target):
    for seed, size in enumerate(SIZES):
        a, b = both(source, size, seed)
        compare(a, b, lambda im: im.im.convert(target), f"{source}>{target}")


@pytest.mark.parametrize("target", ["RGB", "RGBA", "LA", "L", "PA", "P", "YCbCr", "CMYK", "HSV", "1", "F", "RGBX"])
@pytest.mark.parametrize("source", ["P", "PA"])
def test_rgba_palette(source, target):
    a, b = both(source, (65, 9))
    pal = np.random.default_rng(5).integers(0, 256, 1024, np.uint8).tobytes()
    a.putpalette(pal, "RGBA")
    b.putpalette(pal, "RGBA")
    a.load(), b.load()
    compare(a, b, lambda im: im.im.convert(target), f"{source}>{target}")


@pytest.mark.parametrize("target", ["RGBA", "RGBa", "LA", "La", "RGB", "L", "nope"])
@pytest.mark.parametrize("source", ["1", "L", "I", "I;16", "RGB", "RGBA", "P", "F"])
def test_transparent(source, target):
    for seed, size in enumerate(SIZES + ((3000, 5),)):
        a, b = both(source, size, seed)
        for t in (0, 255, 64, 300, (64, 0, 128), (255, 255, 0), (1, 2), "abc", 1.5):
            compare(a, b, lambda im: im.im.convert_transparent(target, t), f"{source}>{target} {t}")
        if source == "RGB":
            t = a.getpixel((size[0] - 1, size[1] - 1))
            compare(a, b, lambda im: im.im.convert_transparent(target, t), f"{source}>{target} {t}")


def test_matrix():
    rng = np.random.default_rng(3)
    for seed, size in enumerate(SIZES):
        for mode in ("RGB", "YCbCr", "HSV", "LAB", "L", "RGBA"):
            a, b = both(mode, size, seed)
            m = tuple(rng.normal(0.3, 0.5, 12).tolist())
            m = m[:3] + (rng.normal(0, 60),) + m[4:]
            compare(a, b, lambda im: im.im.convert_matrix("RGB", m), mode)
            compare(a, b, lambda im: im.im.convert_matrix("L", m[:4]), mode)
            compare(a, b, lambda im: im.im.convert_matrix("L", m[:5]), mode)
            compare(a, b, lambda im: im.im.convert_matrix("RGBA", m), mode)


def cube(mode, extra=None):
    """Every 24-bit colour once, as 4096x4096."""
    n = np.arange(1 << 24, dtype="<u4") | 0xFF000000
    if extra is not None:
        n = (n & 0xFFFFFF) | np.uint32(extra << 24)
    data = n.tobytes()
    raw = {"RGB": "RGBX", "YCbCr": "YCbCrX"}.get(mode, mode)
    if mode == "HSV":
        return tuple(m.merge("HSV", m.frombytes("RGB", (4096, 4096), data, "raw", "RGBX").split()) for m in (Real, Ours))
    return tuple(m.frombytes(mode, (4096, 4096), data, "raw", raw) for m in (Real, Ours))


@pytest.mark.parametrize("target", ["L", "1", "F", "YCbCr", "HSV"])
def test_all_rgb(target):
    a, b = cube("RGB")
    compare(a, b, lambda im: im.im.convert(target), target)


@pytest.mark.parametrize("source", ["YCbCr", "HSV"])
def test_all_to_rgb(source):
    a, b = cube(source)
    compare(a, b, lambda im: im.im.convert("RGB"), source)


def test_all_alpha_products():
    c, al = np.meshgrid(np.arange(256, dtype=np.uint8), np.arange(256, dtype=np.uint8))
    px = np.dstack([c, c[:, ::-1], c, al]).tobytes()
    for source, target in (("RGBA", "RGBa"), ("RGBa", "RGBA"), ("RGBa", "RGB"), ("CMYK", "RGB"), ("CMYK", "HSV")):
        a, b = (m.frombytes(source, (256, 256), px) for m in (Real, Ours))
        assert compare(a, b, lambda im: im.im.convert(target), f"{source}>{target}")


def test_floats_and_ints():
    f = np.array([0, -1, 0.5, 254.9, 255, 256, 2**31, -(2.0**31), 2**31 - 128, 1e30, -1e30, np.nan, np.inf, -np.inf, 3.7, -3.7], "<f4").tobytes()
    i = np.array([0, -1, 255, 256, 65535, 65536, 2**31 - 1, -(2**31), 16777217, 7, 8, 9], "<i4").tobytes()
    for data, mode, targets in ((f, "F", "LI"), (i, "I", ("L", "F", "RGB", "HSV", "I;16", "I;16B"))):
        a, b = (m.frombytes(mode, (len(data) // 4, 1), data) for m in (Real, Ours))
        for t in targets:
            assert compare(a, b, lambda im: im.im.convert(t), t)


def test_convert_into():
    for source, target in (("RGB", "L"), ("L", "RGB"), ("RGB", "RGB"), ("L", "P"), ("RGBA", "La"), ("P", "RGB")):
        a, b = both(source, (37, 11))

        def run(m, im):
            out = m.new(target, im.size)
            im.im.convert_into(out.im)
            return out.im

        x, ex = attempt(lambda: run(Real, a))
        y, ey = attempt(lambda: run(Ours, b))
        assert ex == ey
        if ex is None:
            same(a._new(x), b._new(y), f"{source}>{target}")


def test_same_mode_shares_pixels():
    im = Ours.new("RGB", (9, 9), (1, 2, 3))
    new = im.convert("RGB")
    assert new.im.rptr == im.im.rptr
    new.putpixel((0, 0), (9, 9, 9))
    assert im.getpixel((0, 0)) == (1, 2, 3)
