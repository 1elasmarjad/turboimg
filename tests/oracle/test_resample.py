"""Every filter, mode and shape of `im.resize`, against Pillow."""
import numpy as np
import PIL.Image
import pytest
import turboimg.Image
from parity import both, same, words
from turboimg._core import geometry

FILTERS = [f for f in PIL.Image.Resampling if f != PIL.Image.Resampling.NEAREST]
MODES = ["L", "I", "F", "I;16", "I;16B", "LA", "La", "RGB", "RGBA", "RGBX", "RGBa", "CMYK", "YCbCr", "LAB", "HSV"]
RNG = np.random.default_rng(5)


@pytest.fixture(autouse=True, params=[0, 256], ids=["fastest", "plain"])
def kernels(request, monkeypatch):
    """Once with the machine code for newer CPUs, if this is one, and once without."""
    monkeypatch.setattr(geometry, "_PLAIN", request.param)


def pair(mode, size, seed=0):
    if mode == "I;16B":
        a, b = both("I;16", size, seed)
        data = a.tobytes()
        return PIL.Image.frombytes(mode, size, data), turboimg.Image.frombytes(mode, size, data)
    return both(mode, size, seed)


def check(mode, size, out, how, box=None, seed=0):
    a, b = pair(mode, size, seed)
    same(a.resize(out, how, box), b.resize(out, how, box), f"{size}->{out} {how!r} box={box}")


@pytest.mark.parametrize("how", FILTERS)
@pytest.mark.parametrize("mode", MODES)
def test_modes(mode, how):
    for i, (size, out) in enumerate([
        ((64, 48), (32, 24)), ((64, 48), (128, 96)), ((101, 67), (40, 90)), ((101, 67), (230, 13)),
        ((33, 200), (31, 20)), ((200, 33), (20, 31)), ((57, 41), (57, 19)), ((57, 41), (23, 41)),
    ]):
        check(mode, size, out, how, seed=i)


@pytest.mark.parametrize("how", FILTERS)
@pytest.mark.parametrize("mode", ["L", "RGB", "RGBA", "F", "I", "I;16"])
def test_tiny(mode, how):
    for size in [(1, 1), (1, 9), (9, 1), (2, 3), (5, 5)]:
        for out in [(1, 1), (2, 2), (7, 1), (1, 7), (40, 3), (3, 40), (33, 35)]:
            check(mode, size, out, how, seed=sum(size))


@pytest.mark.parametrize("how", FILTERS)
@pytest.mark.parametrize("mode", ["L", "RGB", "RGBX"])
def test_round_ratios(mode, how):
    """Their weights are short, except where the image edge cuts the filter off."""
    for w, h in [(160, 96), (163, 99), (48, 200), (17, 33)]:
        for up, down in [(1, 2), (1, 4), (1, 8), (2, 1), (4, 1), (3, 2), (2, 3), (3, 4)]:
            x, y = (v // down * down for v in (w, h))
            if x and y:
                check(mode, (x, y), (x * up // down, y * up // down), how)


@pytest.mark.parametrize("how", FILTERS)
def test_random(how):
    for i in range(60):
        mode = MODES[RNG.integers(len(MODES))]
        size = tuple(int(v) for v in RNG.integers(1, 260, 2))
        out = tuple(int(v) for v in np.exp(RNG.uniform(0, 6.2, 2)))
        box = None
        if i % 2:
            x = np.sort(RNG.uniform(0, size[0], 2))
            y = np.sort(RNG.uniform(0, size[1], 2))
            if i % 4 == 1:
                x, y = np.round(x * 4) / 4, np.floor(y)
            box = (float(x[0]), float(y[0]), float(x[1]), float(y[1]))
        check(mode, size, out, how, box, seed=i)


@pytest.mark.parametrize("how", FILTERS)
@pytest.mark.parametrize("mode", ["L", "RGB", "RGBA", "F", "I;16"])
def test_large(mode, how):
    """Big enough to use every thread, on each of the three routes."""
    for out in [(150, 100), (600, 450), (1600, 1200), (1201, 77), (77, 901), (1200, 300), (333, 900)]:
        check(mode, (1200, 900), out, how, seed=out[0])


@pytest.mark.parametrize("mode", ["L", "RGB", "F", "I;16"])
def test_empty_source(mode):
    for size in [(0, 0), (0, 5), (5, 0)]:
        for how in PIL.Image.Resampling:
            a, b = PIL.Image.new(mode, size), turboimg.Image.new(mode, size)
            same(a.resize((9, 7), how), b.resize((9, 7), how), f"{size} {how!r}")


@pytest.mark.parametrize("args", [
    ((0, 5), 3), ((5, -1), 3), ((5, 5), 3, (-1, 0, 5, 5)), ((5, 5), 3, (0, 0, 50, 5)), ((5, 5), 3, (4, 0, 3, 5)), ((5, 5), 9),
    ((5, 5), 3, (4, 4, 4, 9)), ((5.5, 5), 3),
    ((5, 5), 3, (1, 2)), ((5, 5), 3, [1, 2]), ((5, 5), 3, 7), ((5, 5), 3, "abcd"), ((5, 5), 3, (0, 0, 1, "x")), ((5, 5), 3, (0, 0, 1e300, 5)),
    ((5,), 3), (5, 3), ((5, 5), 2.0),
])
@pytest.mark.parametrize("mode", ["L", "P"])
def test_errors(mode, args):
    a, b = both(mode, (20, 20))
    results = []
    for im in (a.im, b.im):
        try:
            results.append(im.resize(*args).size)
        except Exception as e:  # noqa: BLE001
            results.append((type(e), words(e)))
    assert results[0] == results[1]


@pytest.mark.parametrize("mode", ["L", "LA", "RGB", "I;16"])
def test_nearest_boxes(mode):
    """The size of a box is a C float: its last bit decides where a position between two pixels falls."""
    for i, ((w, h), out) in enumerate([((33, 129), (21, 58)), ((33, 129), (17, 58)), ((33, 129), (15, 48)), ((640, 427), (150, 150)), ((101, 67), (39, 70))]):
        a, b = both(mode, (w, h), i)
        for part in range(12):
            wide = w * (1 + part) / 13 if part % 2 else w
            high = min(wide * out[1] / out[0], h)
            box = ((w - wide) * 0.5, (h - high) * 0.5, (w - wide) * 0.5 + wide, (h - high) * 0.5 + high)
            same(a.resize(out, 0, box), b.resize(out, 0, box), f"{w, h}->{out} box={box}")
