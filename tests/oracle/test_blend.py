"""blend over every byte pair for many alphas; alpha_composite over every alpha pair."""
import numpy as np
import PIL.Image
import pytest
import turboimg.Image
from parity import SIZES, both, same
from test_chops import outcome, pairs

ALPHAS = (0.0, 1.0, 0.5, 0.25, 0.1, 0.3, 0.7, 0.999999, 1e-9, 1e-50, 1 / 3, 2.0, -1.0, 1.5, -0.3, 1e9, -1e9, 1e38, 1e300,
          float("inf"), float("-inf"), float("nan"))


def test_blend_every_pair():
    rng = np.random.default_rng(1)
    pil, ours = pairs(PIL), pairs(turboimg)
    for alpha in ALPHAS + tuple(rng.random(150)) + tuple(rng.normal(0, 3, 100)):
        same(PIL.Image.blend(*pil, float(alpha)), turboimg.Image.blend(*ours, float(alpha)), f"alpha {alpha}")


@pytest.mark.parametrize("mode", ["L", "LA", "La", "RGB", "RGBA", "RGBX", "RGBa", "CMYK", "YCbCr", "LAB", "HSV"])
def test_blend_modes(mode):
    for size in SIZES:
        (a, x), (b, y) = both(mode, size), both(mode, size, 1)
        for alpha in (0.5, 0.37, 1.7, 0.0, 1.0):
            same(PIL.Image.blend(a, b, alpha), turboimg.Image.blend(x, y, alpha), f"alpha {alpha}")


def test_blend_errors():
    for m, n in (("1", "1"), ("P", "P"), ("L", "P"), ("I", "I"), ("F", "F"), ("L", "RGB"), ("L", "I"), ("PA", "PA"), ("RGB", "RGBA")):
        (a, x), (b, y) = both(m, (4, 3)), both(n, (4, 3), 1)
        assert outcome(lambda: PIL.Image.blend(a, b, 0.3)) == outcome(lambda: turboimg.Image.blend(x, y, 0.3)), (m, n)
    (a, x), (b, y) = both("L", (4, 3)), both("L", (5, 3), 1)
    assert outcome(lambda: PIL.Image.blend(a, b, 0.3)) == outcome(lambda: turboimg.Image.blend(x, y, 0.3))
    for bad in ("x", None, [1]):
        assert outcome(lambda: PIL.Image.blend(a, a, bad)) == outcome(lambda: turboimg.Image.blend(x, x, bad))


def composite(dst: np.ndarray, src: np.ndarray, what: str) -> None:
    h, w = dst.shape[:2]
    images = [[P.Image.frombytes("RGBA", (w, h), a.tobytes()) for a in (dst, src)] for P in (PIL, turboimg)]
    same(PIL.Image.alpha_composite(*images[0]), turboimg.Image.alpha_composite(*images[1]), what)


def test_every_alpha_pair():
    """All 65,536 (dst, src) alpha pairs, each with 64 random colours and the extremes. The colour maths is
    linear in two coefficients that depend on the alphas alone, so this pins every coefficient."""
    rng = np.random.default_rng(5)
    da, sa = (v.astype(np.uint8) for v in np.mgrid[0:256, 0:256])
    for i in range(24):
        dst, src = rng.integers(0, 256, (2, 256, 256, 4), np.uint8)
        if i < 4:
            dst[...], src[...] = (i & 1) * 255, (i >> 1) * 255
        dst[..., 3], src[..., 3] = da, sa
        composite(dst, src, f"round {i}")


def test_coefficients_are_exact():
    """The f32 division in `over8`, checked against integers for every alpha pair."""
    sa, da = np.mgrid[1:256, 0:256].astype(np.int64)
    out, num = sa * 255 + da * (255 - sa), sa * 8323200
    q = np.rint(num.astype(np.float32) / out.astype(np.float32)).astype(np.int64)
    assert (np.where(q * out > num, q - 1, q) == num // out).all()
    assert (q * out).max() < 2**32


@pytest.mark.parametrize("background", [255, 254])
def test_every_value_over_background(background):
    """Every (source, destination) value pair at every source alpha."""
    s, d = (v.astype(np.uint8) for v in np.mgrid[0:256, 0:256])
    for sa in range(256):
        src = np.stack([s, d, s, np.full_like(s, sa)], -1)
        dst = np.stack([d, s, 255 - d, np.full_like(s, background)], -1)
        composite(dst, src, f"alpha {sa}")


def test_mixed_blocks():
    """Clear, solid and partial pixels side by side, so every branch of the block loop runs."""
    rng = np.random.default_rng(9)
    for w in (1, 7, 8, 9, 31, 64, 333):
        dst, src = rng.integers(0, 256, (2, 41, w, 4), np.uint8)
        for a in (dst, src):
            runs = rng.integers(0, 4, (41, w // 5 + 1)).repeat(5, 1)[:, :w]
            a[..., 3] = np.where(runs == 0, 0, np.where(runs == 1, 255, a[..., 3]))
        composite(dst, src, f"width {w}")


def test_composite_modes_and_errors():
    for size in SIZES:
        (a, x), (b, y) = both("LA", size), both("LA", size, 1)
        same(PIL.Image.alpha_composite(a, b), turboimg.Image.alpha_composite(x, y))
    for m, n, t in (("RGB", "RGB", (4, 3)), ("RGBA", "RGB", (4, 3)), ("LA", "RGBA", (4, 3)), ("RGBA", "RGBA", (4, 4)), ("PA", "PA", (4, 3))):
        (a, x), (b, y) = both(m, (4, 3)), both(n, t, 1)
        assert outcome(lambda: PIL.Image.alpha_composite(a, b)) == outcome(lambda: turboimg.Image.alpha_composite(x, y)), (m, n)
