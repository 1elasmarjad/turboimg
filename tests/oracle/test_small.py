"""Small images take short cuts through the C connector; at and around its limits both ways must agree with Pillow."""
import random
import sys

import PIL.Image as RI
import pytest

import turboimg.Image as OI

MODES = ("1", "L", "P", "I", "F", "I;16", "I;16B", "LA", "La", "PA", "RGB", "YCbCr", "LAB", "HSV", "RGBA", "RGBa", "RGBX", "CMYK")
SIZES = ((1, 1), (7, 5), (64, 64), (128, 127), (128, 128), (255, 256), (256, 256), (300, 300))


def pair(mode, size, seed=0, colors=None):
    rng = random.Random(seed)
    n = size[0] * size[1] * 4
    raw = bytes(rng.choices(range(256) if colors is None else colors, k=n))
    out = []
    for I in (RI, OI):
        px = {"1": "L", "I;16": "I;16", "I;16B": "I;16B"}.get(mode, "RGBA" if mode in ("LA", "La", "PA") else mode)
        im = I.frombytes(px, size, raw[: size[0] * size[1] * {"L": 1, "P": 1, "I;16": 2, "I;16B": 2}.get(px, 3 if px in ("RGB", "YCbCr", "LAB", "HSV") else 4)])
        if px != mode:
            im = im.convert("LA").convert(mode) if mode in ("La", "PA") else im.convert(mode)
        out.append(im)
    return out


def result(f):
    try:
        r = f()
    except Exception as e:  # noqa: BLE001
        return type(e), str(e).replace("must be sequence", "must be tuple")  # Python 3.14 changed the word
    if isinstance(r, tuple) and r and hasattr(r[0], "tobytes"):
        return [(i.mode, i.size, i.tobytes()) for i in r]
    return (r.mode, r.size, r.tobytes()) if hasattr(r, "tobytes") else repr(r)  # nan is not nan


def same(a, b, f):
    assert result(lambda: f(a)) == result(lambda: f(b))


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("size", SIZES)
def test_reads(mode, size):
    a, b = pair(mode, size, colors=(0, 9, 255))
    for f in (
        lambda im: im.split(), lambda im: im.getbbox(), lambda im: im.getbbox(alpha_only=False), lambda im: im.getcolors(),
        lambda im: im.getcolors(2), lambda im: im.getcolors(0), lambda im: im.getcolors(256), lambda im: im.getcolors(5000),
        lambda im: len(im.im), lambda im: im.im.getbbox(1), lambda im: im.im.getbbox(),
    ):
        same(a, b, f)


@pytest.mark.parametrize("mode", MODES)
def test_nearest(mode):
    a, b = pair(mode, (61, 43))
    for size in ((1, 1), (30, 21), (61, 43), (61, 20), (122, 86), (400, 300)):
        for box in (None, (0, 0, 61, 43), (1.5, 2.25, 60.1, 42.9), (3, 4, 33, 25), (5, 5, 5, 9), (-1, 0, 5, 5), (0, 0, 62, 5), (1, 2, 3)):
            same(a, b, lambda im: im.resize(size, 0, box))
    for size in ((0, 5), (5, -1), (5,), (5.0, 5), "ab"):
        same(a, b, lambda im: im.resize(size, 0))


@pytest.mark.parametrize("mode", MODES)
def test_empty_box(mode):
    a, b = (I.new(mode, (40, 30)) for I in (RI, OI))
    for f in (lambda im: im.getbbox(), lambda im: im.getbbox(alpha_only=False)):
        same(a, b, f)
        for im in (a, b):
            im.putpixel((13, 7), (0, 9, 0, 0)[: len(im.getbands())] if len(im.getbands()) > 1 else 9)
        same(a, b, f)


def test_split_bands_are_their_own():
    _, im = pair("RGBA", (32, 32))
    before = im.tobytes()
    bands = im.split()
    kept = [band.tobytes() for band in bands]
    bands[0].paste(7, (0, 0, 32, 32))
    bands[1].putpixel((0, 0), 1)
    assert im.tobytes() == before
    assert [b.tobytes() for b in bands[2:]] == kept[2:]
    assert bands[0].getextrema() == (7, 7)


def test_many_colors():
    a, b = pair("RGB", (640, 480))
    for limit in (1, 255, 256, 257, 400_000):
        same(a, b, lambda im: im.getcolors(limit))
    a, b = (I.new("RGB", (640, 480), (1, 2, 3)) for I in (RI, OI))
    for im in (a, b):
        im.paste((9, 9, 9), (600, 470, 640, 480))
    same(a, b, lambda im: im.getcolors())


def test_pixel_access():
    for I in (RI, OI):
        im = I.new("RGB", (4, 4), (1, 2, 3))
        for flag in (0, 1, True, False):
            assert im.im.pixel_access(flag)[1, 1] == (1, 2, 3)
        with pytest.raises(ValueError):
            im.im.pixel_access(1)[1, 1] = (0, 0, 0)
        with pytest.raises(TypeError):
            im.im.pixel_access(0, 0)
        with pytest.raises(TypeError):
            im.im.pixel_access("a")


@pytest.mark.parametrize("size", SIZES)
def test_merge(size):
    for mode in MODES:
        count = len(RI.new(mode, (1, 1)).getbands())
        results = []
        for I, at in ((RI, 0), (OI, 1)):
            bands = [pair("L", size, seed)[at] for seed in range(count)]
            shades = [pair("P", size, seed)[at] for seed in range(count)]
            other = [*bands[:-1], pair("L", (3, 3))[at]]
            results.append([
                result(lambda: I.core.merge(mode, *(b.im for b in each)).getbbox() and I.Image()._new(I.core.merge(mode, *(b.im for b in each))))
                for each in (bands, shades, other, bands[:-1], bands * 2)
            ] + [result(lambda: I.merge(mode, bands)), result(lambda: I.core.merge(mode, *bands))])
        for a, b in zip(*results):
            assert str(a).replace("PIL.Image.Image", "Image") == str(b).replace("turboimg.Image.Image", "Image") or a[0] is b[0] is TypeError


def test_draw_ink():
    colors = (0, 1, 7, 255, 256, 300, -1, -300, 2**24, 2**30, 2**31 - 1, 2**31, 2**33, -(2**31), 1.5, True, None, "red", (), (5,), (300,), (1, 2),
              (1, 2, 3), (1, 2, 3, 4), (1, 2, 3, 4, 5), (300, -5, 2), (1.5, 2, 3), (True, False, 3), [1, 2, 3], (256, 0, 0, 0), (0, 0, 0, 0))
    for mode in MODES:
        for color in colors:
            answers = []
            for I in (RI, OI):
                im = I.new(mode, (3, 3))
                answers.append(result(lambda: I.core.draw(im.im, 0).draw_ink(color)))
            assert answers[0] == answers[1], (mode, color)


def test_ints_of_every_size():
    """The connector reads small ints itself. Sizes around its limits, as coordinates, colours and pixels."""
    powers = (0, 1, 7, 8, 15, 16, 29, 30) + (() if sys.platform == "win32" else (31, 32, 59, 60, 61))  # there Pillow trips on them itself
    values = [s * (2**p + d) for p in powers for d in (-1, 0, 1) for s in (1, -1)]
    for v in values:
        for mode, color in (("I", v), ("L", v), ("RGB", (v, 1, 2)), ("I;16", v)):
            answers = []
            for I in (RI, OI):
                im = I.new(mode, (4, 4))
                px = im.load()
                answers.append([
                    result(lambda: px.__setitem__((1, 1), color)), result(lambda: im.putpixel((2, 1), color)), result(lambda: px[v, 0]),
                    result(lambda: im.getpixel((0, v))), result(lambda: im.putdata([0, v, 5]) if mode != "RGB" else im.putdata([(v, 0, 0)])), im.tobytes(),
                ])
            assert answers[0] == answers[1], (mode, v)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("size", [(97, 61), (512, 512), (521, 517)])
def test_paste_and_crop_past_the_edges(mode, size):
    pairs = pair(mode, size), pair(mode, (200, 150), 1)
    masks = {m: pair(m, (200, 150), 2) for m in ("1", "L", "LA", "RGBA", "RGBa")}
    rng = random.Random(7)
    places = [(rng.randrange(-210, size[0] + 9), rng.randrange(-160, size[1] + 9)) for _ in range(8)]

    def steps(k):
        base, top = pairs[0][k], pairs[1][k]
        for i, (x, y) in enumerate(places):
            before = base.copy()
            how = [None, *masks][i % 6]
            colour = 1 if len(base.getbands()) == 1 else tuple(range(40, 40 + len(base.getbands())))
            if how is None:
                base.paste(top, (x, y))
                base.paste(colour, (x + 9, y + 9, x + 60, y + 33))
            else:
                base.paste(top, (x, y), masks[how][k])
                yield result(lambda: base.paste(colour, (x, y), masks[how][k]))  # Pillow refuses some
            yield before.tobytes()  # the copy must not have changed with it
            yield base.crop((x, y, x + 120, y + 99)).tobytes()
        yield base.tobytes()

    for i, (a, b) in enumerate(zip(steps(0), steps(1), strict=True)):
        assert a == b, i


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("size", [(5, 4), (300, 300), (700, 500)])
def test_writing_to_shared_pixels(mode, size):
    def steps(im):
        value = im.getpixel((3, 3))
        other = im.copy()
        other.putpixel((0, 0), value)
        third = other.copy()
        im.putpixel((1, 1), value)
        third.load()[2, 2] = value
        other.putpixel((-1, -1), value)
        return [i.tobytes() for i in (im, other, third)]

    a, b = pair(mode, size)
    assert steps(a) == steps(b)
