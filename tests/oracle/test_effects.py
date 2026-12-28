"""Generated images. Noise and spread are random, so those tests look at ranges and distributions."""
import math

import numpy as np
import PIL.Image as RealImage
import pytest
import turboimg.Image as OurImage
from parity import MODES, both, same
from test_chops import outcome


@pytest.mark.parametrize("size", [(1, 1), (1, 5), (5, 1), (2, 2), (37, 23), (300, 200), (1000, 700), (0, 5)])
@pytest.mark.parametrize("extent", [
    (-3, -2.5, 2, 2.5), (-0.75, 0.05, -0.74, 0.06), (-2, 0, -2, 0), (0, 0, 0, 1), (-1e300, -1, 1e300, 1),
    (0.25, -1e-9, 0.2500001, 1e-9), (-1.2500001, -1e-7, -1.2499999, 1e-7), (-0.7500001, -1e-3, -0.7499999, 1e-3),
])
@pytest.mark.parametrize("quality", [2, 3, 100, 255, 1000])
def test_mandelbrot(size, extent, quality):
    if size == (1000, 700) and quality == 1000 and extent[0] != -3:
        pytest.skip("slow in Pillow")
    same(RealImage.effect_mandelbrot(size, extent, quality), OurImage.effect_mandelbrot(size, extent, quality))


@pytest.mark.parametrize("args", [
    ((9, 9), (3, 0, 2, 1), 10), ((9, 9), (0, 3, 1, 2), 10), ((9, 9), (0, 0, 1, 1), 1), ((-1, 9), (0, 0, 1, 1), 9),
    ((9, 9.5), (0, 0, 1, 1), 9), ((9, 9), (0, 0, 1, math.nan), 9), ((9, 9), (0, 0, math.inf, 1), 9), ((9, 9), (0, 0, 1, 1), 2**40),
])
def test_mandelbrot_arguments(args):
    got = [outcome(lambda: mod.effect_mandelbrot(*args)) for mod in (RealImage, OurImage)]
    assert got[0] == got[1]


@pytest.mark.parametrize("sigma", [0, 0.3, 1, 5, 40, 128, 1000, -40, 1e30, math.inf])
def test_noise_distribution(sigma):
    n = 2048
    a = np.asarray(RealImage.effect_noise((n, n), sigma)).ravel()
    b = np.frombuffer(OurImage.effect_noise((n, n), sigma).tobytes(), np.uint8)
    ha, hb = np.bincount(a, minlength=256).astype(float), np.bincount(b, minlength=256).astype(float)
    # Two samples of the same distribution: every bin within 6 standard deviations.
    assert (np.abs(ha - hb) <= 6 * np.sqrt(ha + hb) + 3).all()
    both_seen = ha + hb > 50
    chi = ((ha - hb)[both_seen] ** 2 / (ha + hb)[both_seen]).sum()
    assert chi < both_seen.sum() + 6 * math.sqrt(2 * both_seen.sum())


def test_noise_has_no_pattern():
    a = np.frombuffer(OurImage.effect_noise((1000, 1000), 30).tobytes(), np.uint8).reshape(1000, 1000) - 127.5
    var = (a * a).mean()
    for dy, dx in ((0, 1), (0, 2), (0, 4), (1, 0), (1, 1), (4, 0), (0, 64)):
        r = (a[dy:, dx:] * a[: 1000 - dy, : 1000 - dx]).mean() / var
        assert abs(r) < 0.006, (dy, dx, r)
    assert OurImage.effect_noise((50, 50), 30).tobytes() != OurImage.effect_noise((50, 50), 30).tobytes()


@pytest.mark.parametrize("mode", [m for m in MODES if m != "I;16"])
def test_spread_nothing(mode):
    a, b = both(mode, (33, 21))
    same(a.effect_spread(0), b.effect_spread(0))
    same(a.effect_spread(1), b.effect_spread(1))


@pytest.mark.parametrize("mode", ["L", "I", "RGB", "I;16", "P"])
@pytest.mark.parametrize("distance", [2, 3, 10, 51, -7, 100000])
def test_spread_takes_neighbours(mode, distance):
    w, h = 240, 180
    ys, xs = np.mgrid[:h, :w]
    data = (ys * 1000 + xs).astype("<i4")
    def offsets(mod):
        out = np.frombuffer(mod.frombytes("I", (w, h), data.tobytes()).effect_spread(distance).tobytes(), "<i4").reshape(h, w)
        return out // 1000 - ys, out % 1000 - xs
    if mode == "I":
        (ay, ax), (by, bx) = offsets(RealImage), offsets(OurImage)
        inner = np.s_[60:-60, 60:-60]
        for a, b in ((ay, by), (ax, bx)):
            if abs(distance) < 100:
                assert (a.min(), a.max()) == (b.min(), b.max())
                assert abs(a[inner].std() - b[inner].std()) < 0.08 * a[inner].std() + 0.05
            else:
                assert ((a == 0).mean() > 0.98) and ((b == 0).mean() > 0.98)
        return
    _, b = both(mode, (w, h), 2)
    out = b.effect_spread(distance)
    assert (out.mode, out.size) == (b.mode, b.size)
    n = len(b.tobytes()) // (w * h)
    assert set(zip(*[iter(out.tobytes())] * n)) <= set(zip(*[iter(b.tobytes())] * n))


@pytest.mark.parametrize("name", ["linear_gradient", "radial_gradient"])
@pytest.mark.parametrize("mode", ["1", "L", "P", "I", "F", "RGB", "LA", "I;16", "nope"])
def test_gradient(name, mode):
    got = [outcome(lambda: getattr(mod, name)(mode)) for mod in (RealImage, OurImage)]
    assert got[0] == got[1]
    if isinstance(got[1], bytes):  # writing to one must not change the next
        getattr(OurImage, name)(mode).putpixel((3, 3), 77)
        assert outcome(lambda: getattr(OurImage, name)(mode)) == got[0]
