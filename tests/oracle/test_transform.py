"""Affine, extent, perspective, quad and mesh transforms with every filter, against Pillow."""
import math

import numpy as np
import PIL.Image
import pytest
import turboimg.Image
from parity import both, MODES, same, words

T = PIL.Image.Transform
FILTERS = (0, 2, 3)
RNG = np.random.default_rng(8)


def check(mode, size, out, method, data, how, seed=0, **opts):
    a, b = both(mode, size, seed)
    same(a.transform(out, method, data, how, **opts), b.transform(out, method, data, how, **opts),
         f"{size}->{out} {method!r} {data} filter {how} {opts}")


def random_affine(size, out):
    """A turn, a scale and a shear around the middle, or an awkward special case."""
    kind = RNG.integers(6)
    t, s = RNG.uniform(0, 2 * math.pi), float(np.exp(RNG.uniform(-2.2, 2.2)))
    if kind == 0:
        t = 0.0
    elif kind == 1:
        t = math.pi / 2 * int(RNG.integers(4))
    a, b = s * math.cos(t), s * math.sin(t)
    d, e = -b + (RNG.uniform(-0.5, 0.5) if kind == 2 else 0), a
    m = [a, b, 0.0, d, e, 0.0]
    m[2] = size[0] / 2 - a * out[0] / 2 - b * out[1] / 2 + RNG.uniform(-9, 9)
    m[5] = size[1] / 2 - d * out[0] / 2 - e * out[1] / 2 + RNG.uniform(-9, 9)
    if kind == 3:
        m = [round(v * 4) / 4 for v in m]
    return m


@pytest.mark.parametrize("how", FILTERS)
@pytest.mark.parametrize("mode", MODES)
def test_affine(mode, how):
    for i in range(40):
        size = tuple(int(v) for v in np.exp(RNG.uniform(0, 5.3, 2)))
        out = tuple(int(v) for v in np.exp(RNG.uniform(0, 5.3, 2)))
        check(mode, size, out, T.AFFINE, random_affine(size, out), how, seed=i)


@pytest.mark.parametrize("how", FILTERS)
@pytest.mark.parametrize("mode", ["L", "RGB", "RGBA", "LA", "I", "F", "I;16", "CMYK"])
def test_perspective_and_quad(mode, how):
    for i in range(25):
        size = tuple(int(v) for v in np.exp(RNG.uniform(1, 5.3, 2)))
        out = tuple(int(v) for v in np.exp(RNG.uniform(1, 5.3, 2)))
        m = [*random_affine(size, out), *(RNG.uniform(-1.5, 1.5, 2) / max(out))]
        check(mode, size, out, T.PERSPECTIVE, m, how, seed=i)
        w, h = size
        corners = np.array([0, 0, 0, h, w, h, w, 0]) + RNG.uniform(-0.4, 0.4, 8) * np.tile([w, h], 4)
        check(mode, size, out, T.QUAD, [float(v) for v in corners], how, seed=i)


@pytest.mark.parametrize("how", FILTERS)
@pytest.mark.parametrize("mode", ["L", "RGB", "RGBA", "LA", "F", "I;16", "P"])
def test_extent_mesh_and_fill(mode, how):
    size = (97, 61)
    for i, box in enumerate([(0, 0, 97, 61), (10, 5, 60, 50), (-20, -10, 120, 90), (0.5, 0.25, 48.5, 30.75), (97, 61, 0, 0)]):
        check(mode, size, (130, 90), T.EXTENT, box, how, seed=i)
        color = {"RGB": (9, 80, 200), "RGBA": (9, 80, 200, 77), "LA": (50, 90)}.get(mode, 50)
        check(mode, size, (130, 90), T.EXTENT, box, how, seed=i, fillcolor=color)
        check(mode, size, (130, 90), T.AFFINE, (0.9, 0.3, -5, -0.3, 0.9, 12), how, seed=i, fillcolor=color)
    mesh = [((0, 0, 50, 40), (0, 0, 5, 61, 90, 55, 97, 3)), ((50, 0, 130, 40), (97, 0, 97, 61, 0, 61, 0, 0)),
            ((-10, 40, 60, 95), (0, 0, 0, 30, 40, 30, 40, 0))]
    check(mode, size, (130, 90), T.MESH, mesh, how)


@pytest.mark.parametrize("how", FILTERS)
@pytest.mark.parametrize("mode", ["L", "RGB", "F", "RGBA", "I"])
def test_large(mode, how):
    size = (1200, 800)
    a, b = both(mode, size, 2 if how == 2 else 0)
    for angle in (17, 45, 91.5, 179, 300):
        same(a.rotate(angle, how), b.rotate(angle, how), f"rotate {angle}")
        same(a.rotate(angle, how, expand=True), b.rotate(angle, how, expand=True), f"rotate {angle} expand")
    m = (1.05, 0.12, -40, 0.04, 1.1, -25, 6e-5, 9e-5)
    same(a.transform(size, T.PERSPECTIVE, m, how), b.transform(size, T.PERSPECTIVE, m, how), "perspective")


@pytest.mark.parametrize("how", FILTERS)
def test_smooth(how):
    """Flat and slowly changing areas land samples right next to whole numbers."""
    y, x = np.mgrid[0:300, 0:400]
    for pic in (np.full((300, 400), 255), x // 2 % 256, (x + y) // 7 % 256, (x > 150) * 255):
        data = np.stack([pic, pic[::-1], np.full((300, 400), 200)], -1).astype(np.uint8).tobytes()
        a, b = (m.frombytes("RGB", (400, 300), data) for m in (PIL.Image, turboimg.Image))
        for angle in (0.001, 10, 90.0001):
            same(a.rotate(angle, how), b.rotate(angle, how), f"rotate {angle}")
        for box in ((0, 0, 200, 150), (1, 1, 401, 301), (0.5, 0.5, 100.5, 75.5)):
            for im, other in ((a, b), (a.convert("L"), b.convert("L"))):
                same(im.transform((400, 300), T.EXTENT, box, how), other.transform((400, 300), T.EXTENT, box, how), f"extent {box}")


@pytest.mark.parametrize("mode", ["L", "RGB", "I", "F", "I;16", "P", "1"])
def test_nearest_resize(mode):
    for i in range(40):
        size = tuple(int(v) for v in np.exp(RNG.uniform(0, 5.5, 2)))
        out = tuple(int(v) for v in np.exp(RNG.uniform(0, 5.5, 2)))
        if i % 3 == 0:
            out = (size[0] * 2, size[1] * 2)
        a, b = both(mode, size, i)
        box = None
        if i % 2:
            x, y = np.sort(RNG.uniform(0, size[0], 2)), np.sort(RNG.uniform(0, size[1], 2))
            box = (float(x[0]), float(y[0]), float(x[1]), float(y[1]))
        same(a.resize(out, 0, box), b.resize(out, 0, box), f"{size}->{out} box={box}")


@pytest.mark.parametrize("mode", ["L", "RGB", "I", "F", "I;16", "I;16B", "LA", "P", "1"])
def test_nearest_small(mode):
    """Every way to lay the pixels of a row out in shuffles: small sizes, round ratios, mirrored maps."""
    for i in range(250):
        size = tuple(int(v) for v in RNG.integers(1, 71, 2))
        out = tuple(int(v) for v in RNG.integers(1, 71, 2))
        if i % 5 == 0:
            up, down = ((1, 2), (2, 1), (3, 1), (3, 2), (1, 3), (1, 5), (4, 1))[RNG.integers(7)]
            size = tuple(v * down for v in size)
            out = tuple(v // down * up for v in size)
        a, b = both("I;16" if mode == "I;16B" else mode, size, i)
        if mode == "I;16B":
            a, b = (lib.frombytes(mode, size, a.tobytes()) for lib in (PIL.Image, turboimg.Image))
        box = None
        if i % 2:
            x, y = np.sort(RNG.integers(0, 4 * size[0] + 1, 2) / 4), np.sort(RNG.uniform(0, size[1], 2))
            box = (float(x[0]), float(y[0]), float(x[1]), float(y[1]))
        same(a.resize(out, 0, box), b.resize(out, 0, box), f"{size}->{out} box={box}")
        m = (float(RNG.uniform(-3, 3)), 0, float(RNG.uniform(-9, 70)), 0, float(RNG.uniform(-3, 3)), float(RNG.uniform(-9, 70)))
        same(a.transform(out, T.AFFINE, m), b.transform(out, T.AFFINE, m), f"{size}->{out} {m}")


@pytest.mark.parametrize("args", [
    ((0, 0, 5, 5), 0, (1, 0, 0, 0, 1)), ((0, 0, 5, 5), 2, (1, 0, 0, 0, 1, 0)), ((0, 0, 5, 5), 7, (1, 0, 0, 0, 1, 0)),
    ((0, 0, 5, 5), 0, (1, 0, 0, 0, 1, 0), 1), ((0, 0, 5, 5), 3, (1,) * 8, 9), ((0, 0, 5, 5), 0, 3), ((0, 0, 5, 5), 0, (1, 0, 0, 0, 1, "x")),
    ((0, 0, 5, 5), 0, (1, 0, 0, 0, 1, 0), 0),
])
def test_errors(args):
    a, b = both("L", (8, 8))
    c, d = both("RGB", (8, 8))
    results = []
    for im, other in ((a, a), (b, b), (a, c), (b, d)):
        try:
            results.append(im.im.copy().transform(args[0], other.im, *args[1:]))
        except Exception as e:  # noqa: BLE001
            results.append((type(e), words(e)))
    assert results[0] == results[1]
    assert results[2] == results[3]
