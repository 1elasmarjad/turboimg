"""`core.draw` against Pillow's: random shapes in every mode, blended or not, and every odd argument."""
from __future__ import annotations

import random
import re
from array import array

import numpy as np
import PIL.Image as RealImage
import PIL.ImageDraw as RealDraw
import PIL.ImageFont as RealFont
import PIL.ImagePath as RealPath
import pytest
import turboimg.Image as OurImage
import turboimg.ImageDraw as OurDraw
import turboimg.ImageFont as OurFont
import turboimg.ImagePath as OurPath
from parity import both, same, words

MODES = ("1", "L", "P", "I", "F", "I;16", "I;16L", "I;16B", "LA", "PA", "RGB", "RGBA", "RGBX", "RGBa", "CMYK", "YCbCr",
         "LAB", "HSV")
CHEAP = ("L", "I;16", "RGB", "RGBA")
SHAPES = ("line", "lines", "points", "rectangle", "polygon", "ellipse", "arc", "chord", "pieslice", "outline")
SIZES = ((1, 1), (7, 5), (40, 33), (131, 67), (3, 200))


def outcome(f, *args):
    """What a call gave: its result, or its error's type and message."""
    try:
        return f(*args)
    except Exception as e:  # noqa: BLE001
        # Python words a wrong number of arguments differently for a method written in C, and
        # Pillow's SystemErrors (it returns a result with an exception set) name an address.
        text = words(e)
        odd = isinstance(e, SystemError) or re.search(r"(takes|missing) .*argument", text)
        return type(e).__name__, "" if odd else text


def pair(mode, size, seed=0):
    if mode in ("I;16L", "I;16B"):
        images = RealImage.new(mode, size), OurImage.new(mode, size)
        data = np.random.default_rng(seed).integers(0, 256, size[0] * size[1] * 2, np.uint8).tobytes()
        for im in images:
            im.frombytes(data)
        return images
    return both(mode, size, seed)


class Dice:
    def __init__(self, seed, size):
        self.r = random.Random(repr((seed, size)))
        self.w, self.h = size
        self.style = self.r.choice(("int", "float", "half", "mixed"))
        self.reach = self.r.choice((0, 0.1, 1, 4, 300))

    def number(self, n):
        r, pad = self.r, n * self.reach + self.reach
        v = r.uniform(-pad, n + pad)
        style = self.style if self.style != "mixed" else r.choice(("int", "float", "half"))
        return round(v) if style == "int" else round(v * 2) / 2 if style == "half" else v

    def point(self):
        return self.number(self.w), self.number(self.h)

    def points(self, n):
        pts = [self.point() for _ in range(n)]
        if n > 2 and self.r.random() < 0.3:  # flat and repeated edges take their own paths
            i = self.r.randrange(n - 1)
            pts[i + 1] = (pts[i + 1][0], pts[i][1])
        if n > 2 and self.r.random() < 0.2:
            pts[-1] = pts[0]
        return self.shuffle(pts)

    def shuffle(self, pts):
        form = self.r.randrange(4)
        if form == 0:
            return pts
        if form == 1:
            return tuple(pts)
        flat = [v for p in pts for v in p]
        return flat if form == 2 else [list(p) for p in pts]

    def box(self):
        (x0, y0), (x1, y1) = self.point(), self.point()
        if self.r.random() < 0.95:
            x0, x1, y0, y1 = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
        return self.shuffle([(x0, y0), (x1, y1)])

    def width(self):
        return self.r.choice((0, 1, 1, 2, 3, 4, 5, 8, 15, 40, 200))

    def angle(self):
        r = self.r
        return r.choice((r.randrange(-800, 800), r.uniform(-400, 400), r.randrange(-4, 9) * 90, r.randrange(-8, 17) * 45))

    def ink(self):
        return self.r.choice((0, -1, self.r.randrange(-(2**31), 2**31), self.r.randrange(-(2**31), 2**31)))


def shape(name, d):
    """A method name and its arguments; an outline is given as its list of segments."""
    fill = d.r.randrange(2)
    if name == "line":
        return "draw_lines", (d.points(2), d.ink(), d.width())
    if name == "lines":
        return "draw_lines", (d.points(d.r.choice((3, 5, 40))), d.ink(), d.width())
    if name == "points":
        return "draw_points", (d.points(d.r.choice((1, 2, 9, 60))), d.ink())
    if name == "rectangle":
        return "draw_rectangle", (d.box(), d.ink(), fill, d.width())
    if name == "polygon":
        return "draw_polygon", (d.points(d.r.choice((2, 3, 4, 5, 9, 40))), d.ink(), fill, d.width())
    if name == "ellipse":
        return "draw_ellipse", (d.box(), d.ink(), fill, d.width())
    if name == "arc":
        return "draw_arc", (d.box(), d.angle(), d.angle(), d.ink(), d.width())
    if name in ("chord", "pieslice"):
        return "draw_" + name, (d.box(), d.angle(), d.angle(), d.ink(), fill, d.width())
    steps = [("move", d.point())]
    for _ in range(d.r.randrange(1, 5)):
        steps.append(("line", d.point()) if d.r.random() < 0.5 else ("curve", d.point() + d.point() + d.point()))
    if d.r.random() < 0.1:
        steps += [("transform", ((1, 0, 5, 0, 1, 5),)), ("line", d.point()), ("line", d.point())]
    steps.append(("close", ()))
    return "draw_outline", (steps, d.ink(), fill)


def run(module, im, blend, method, args):
    if method == "draw_outline":
        o = module.core.outline()
        for name, a in args[0]:
            getattr(o, name)(*a)
        args = (o, *args[1:])
    return outcome(getattr(module.core.draw(im.im, blend), method), *args)


def compare(mode, size, name, seeds):
    for seed in seeds:
        a, b = pair(mode, size, seed % 3)
        d = Dice((name, mode, seed), size)
        blend = d.r.randrange(2)
        for _ in range(3):
            method, args = shape(name, d)
            r, o = run(RealImage, a, blend, method, args), run(OurImage, b, blend, method, args)
            what = f"{method}{args} blend={blend} seed={seed}"
            assert r == o, what
            same(a, b, what)


@pytest.mark.parametrize("name", SHAPES)
@pytest.mark.parametrize("mode", MODES)
def test_shapes_every_mode(mode, name):
    compare(mode, (40, 33), name, range(12))


@pytest.mark.parametrize("size", SIZES, ids=str)
@pytest.mark.parametrize("name", SHAPES)
@pytest.mark.parametrize("mode", CHEAP)
def test_shapes_every_size(mode, name, size):
    compare(mode, size, name, range(100, 160))


@pytest.mark.parametrize("name", SHAPES)
@pytest.mark.parametrize("mode", ("L", "RGBA"))
def test_large_shapes_take_the_threaded_path(mode, name):
    compare(mode, (1500, 900), name, range(200, 206))


@pytest.mark.parametrize("mode", ("L", "RGB", "RGBA"))
def test_many_points_and_corners(mode):
    r = random.Random(5)
    for n in (33, 200, 3000, 40000):
        a, b = pair(mode, (900, 700), n % 3)
        pts = [(r.uniform(-90, 990), r.uniform(-90, 790)) for _ in range(n)]
        todo = [("draw_points", (pts, 77)), ("draw_lines", (pts[:3000], 1234567, 0)), ("draw_lines", (pts[:300], -5, 9))]
        if n <= 3000:
            todo += [("draw_polygon", (pts, 99, 1)), ("draw_polygon", (pts, 5551212, 0, 1))]
        for method, args in todo:
            for blend in (0, 1):
                assert run(RealImage, a, blend, method, args) == run(OurImage, b, blend, method, args)
                same(a, b, f"{method} n={n} blend={blend}")


@pytest.mark.parametrize("mode", CHEAP)
def test_polygon_through_a_mask(mode):
    for seed in range(30):
        a, b = pair(mode, (60, 41), seed)
        ma, mb = pair("L", (60, 41), seed)
        d = Dice(("mask", mode, seed), (60, 41))
        args = (d.points(5), d.ink(), seed & 1, 1)
        for core, im, m in ((RealImage.core, a, ma), (OurImage.core, b, mb)):
            core.draw(im.im, seed & 2).draw_polygon(*args, m.im)
        same(a, b, str(args))


HUGE = (2**24 + 1, -(2**24) - 3, 2**31, -(2**31) - 7, 2**40, 1e9, -3e9, 1e300, float("inf"), float("-inf"), float("nan"))


@pytest.mark.parametrize("name", [s for s in SHAPES if s not in ("line", "lines", "outline")])
def test_coordinates_past_every_integer(name):
    """Lines are left out: past 2**30 Pillow's own line overflows a C int, which is undefined."""
    r = random.Random(name)
    for i in range(120):
        d = Dice((name, i), (40, 33))
        method, args = shape(name, d)
        flat = [v for p in args[0] for v in (p if isinstance(p, (list, tuple)) else (p,))]
        flat[r.randrange(len(flat))] = r.choice(HUGE[:6] if name not in ("points", "polygon") else HUGE)
        if name in ("ellipse", "arc", "chord", "pieslice") and max(map(abs, flat)) > 5000:
            continue  # Pillow walks every row of these, for minutes
        if name in ("polygon", "rectangle") and max(map(abs, flat)) > 2**29:
            args = (flat, args[1], 1, 0) if name == "rectangle" else args  # sides are lines
            if name == "polygon":
                continue
        args = (flat, *args[1:])
        a, b = pair("RGB", (40, 33))
        assert run(RealImage, a, 0, method, args) == run(OurImage, b, 0, method, args), args
        same(a, b, f"{method}{args}")


def test_ints_past_float_precision():
    for method, args in (
        ("draw_lines", ([(2**24 + 1, 3), (5, 2**24 + 3)], 9, 0)),
        ("draw_lines", ([(2**24 + 1, 3), (5, 2**24 + 3)], 9, 4)),
        ("draw_lines", ([(2**29, 3), (5, 2**28)], 9, 40)),
        ("draw_rectangle", ((-(2**24) - 1, 3, 2**24 + 1, 9), 9, 1)),
        ("draw_polygon", ((-(2**24) - 1, 3, 2**24 + 1, 9, 17, 30), 9, 1)),
        ("draw_polygon", ((-(2**29), -(2**29), 2**29, -(2**29), 2**29, 2**29, -(2**28), 2**29), 9, 1)),
    ):
        a, b = pair("RGB", (40, 33))
        assert run(RealImage, a, 0, method, args) == run(OurImage, b, 0, method, args), args
        same(a, b, method)


class Seq:
    def __init__(self, v):
        self.v = v

    def __len__(self):
        return len(self.v)

    def __getitem__(self, i):
        return self.v[i]


class Num:
    def __init__(self, v):
        self.v = v

    def __float__(self):
        return self.v

    def __index__(self):
        return int(self.v)


BAD_XY = (
    None, 5, "abcd", b"1234567812345678", (), [], (1,), (1, 2), (1, 2, 3), (1, 2, 3, 4, 5), ((1, 2),), ((1, 2), (3,)),
    ((1, 2), (3, 4, 5)), ((1, 2), "ab"), ((1, 2), (3, "b")), ([1, 2], [3, "b"]), ([1, 2], [3]), (1, 2, 3, None),
    ("1", "2", "3", "4"), ((1, 2), 3, 4), (1, 2, (3, 4)), {1: 2}, {1, 2, 3, 4}, (9, 9, 3, 3), (3, 9, 9, 3), (True, 2, 5, 6),
    (Num(1.5), Num(2), 9, 9), ((Num(1.5), 2), (9, Num(8))), Seq([1, 2, 9, 9]), Seq([(1, 2), (9, 9)]), range(4), (1, 2, 3, 2**70),
    ((1, 2), (3, 2**1100)), (np.float64(1.5), np.int64(2), np.float32(9), 9), np.array([1, 2, 9, 9], np.float32),
    np.array([[1, 2], [9, 9]]), array("f", [1, 2, 9, 9]), array("d", [1, 2]), memoryview(b"12345678"), (1j, 2, 3, 4), (x for x in (1, 2)),
)
BAD_INT = (None, "1", 1.5, 2**31, -(2**31) - 1, 2**70, True, Num(3.0), 1j)
CALLS = {
    "draw_lines": ((1, 2, 9, 9), 7, 1), "draw_points": ((1, 2, 9, 9), 7), "draw_rectangle": ((1, 2, 9, 9), 7, 1, 1),
    "draw_polygon": ((1, 2, 9, 9, 4, 20), 7, 1, 1), "draw_ellipse": ((1, 2, 9, 9), 7, 1, 1), "draw_arc": ((1, 2, 9, 9), 10, 200, 7, 1),
    "draw_chord": ((1, 2, 9, 9), 10, 200, 7, 1, 1), "draw_pieslice": ((1, 2, 9, 9), 10, 200, 7, 1, 1),
}


def agree(method, args):
    a, b = pair("RGB", (30, 30))
    fresh = [v if not hasattr(v, "send") else None for v in args]
    r = run(RealImage, a, 0, method, fresh)
    o = run(OurImage, b, 0, method, fresh)
    assert r == o, (method, args)
    same(a, b, f"{method}{args}")


@pytest.mark.parametrize("method", CALLS)
def test_odd_arguments(method):
    good = CALLS[method]
    for xy in BAD_XY:
        agree(method, (xy, *good[1:]))
    for i in range(1, len(good)):
        for v in BAD_INT:
            agree(method, (*good[:i], v, *good[i + 1 :]))
    for n in range(len(good)):
        agree(method, good[:n])
    agree(method, (*good, 1, 2, 3))


def test_odd_draw_arguments():
    for args in ((), (None,), (3, 0), ("im", 0)):
        assert outcome(RealImage.core.draw, *args) == outcome(OurImage.core.draw, *args)
    a, b = pair("RGB", (30, 30))
    for blend in BAD_INT:
        r, o = outcome(RealImage.core.draw, a.im, blend), outcome(OurImage.core.draw, b.im, blend)
        assert type(r) is not tuple is not type(o) or r == o
    for mask in (None, 3, "x"):
        r = outcome(RealImage.core.draw(a.im, 0).draw_polygon, (1, 2, 3, 4), 1, 1, 1, mask)
        assert r == outcome(OurImage.core.draw(b.im, 0).draw_polygon, (1, 2, 3, 4), 1, 1, 1, mask)
    for size, mode in (((30, 30), "RGB"), ((29, 30), "L")):  # Pillow reads past the end of these
        with pytest.raises(ValueError, match="images do not match"):
            OurImage.core.draw(b.im, 0).draw_polygon((1, 2, 3, 4), 1, 1, 1, OurImage.new(mode, size).im)


def test_paths_as_coordinates():
    pts = [(1, 2), (20, 7), (11, 25)]
    a, b = pair("RGB", (30, 30))
    for im, module, p in ((a, RealImage, RealPath.Path(pts)), (b, OurImage, OurPath.Path(pts))):
        d = module.core.draw(im.im, 0)
        d.draw_polygon(p, 0x33FF77, 1)
        d.draw_lines(p, 0x7788, 3)
        d.draw_points(p, 0x12345)
    same(a, b)


INKS = (0, 1, 255, 256, -1, 65535, 65536, 2**31, 2**32, 2**70, 1.0, 1.9, 300.7, -3.5, float("nan"), None, "red", (), (1,), (1, 2), (1, 2, 3),
        (1, 2, 3, 4), (1, 2, 3, 4, 5), (300, -5, 1.5), ("a",), ("a", 2, 3), [1, 2, 3], (1.0,), (1.5, 2.5), (None,), (2**40, 1, 1), True, Num(3.0),
        (Num(3.0), 1, 2), np.uint8(7), np.float32(7.5), (np.uint8(7),) * 3)


@pytest.mark.parametrize("mode", MODES)
def test_ink(mode):
    a, b = pair(mode, (2, 2))
    for ink in INKS:
        r, o = outcome(RealImage.core.draw(a.im, 0).draw_ink, ink), outcome(OurImage.core.draw(b.im, 0).draw_ink, ink)
        assert r == o, ink


@pytest.mark.parametrize("mask_mode", ("1", "L", "RGBA", "RGBa", "RGB", "I;16", "LA"))
@pytest.mark.parametrize("mode", MODES)
def test_bitmap(mode, mask_mode):
    for seed in range(8):
        r = random.Random(seed)
        a, b = pair(mode, (50, 37), seed)
        ma, mb = pair(mask_mode, r.choice(((50, 37), (9, 9), (90, 80), (1, 1), (64, 2))), seed)
        for _ in range(4):
            xy = r.choice(((0, 0), (r.uniform(-60, 60), r.uniform(-60, 60)), (r.randrange(-20, 40), r.randrange(-20, 40))))
            ink = r.randrange(-(2**31), 2**31)
            x = outcome(RealImage.core.draw(a.im, 0).draw_bitmap, xy, ma.im, ink)
            y = outcome(OurImage.core.draw(b.im, 0).draw_bitmap, xy, mb.im, ink)
            assert x == y
            same(a, b, f"{xy} {ink}")


@pytest.mark.parametrize("mask_mode", ("1", "L", "RGBA", "RGBa"))
@pytest.mark.parametrize("mode", ("L", "I;16", "RGB", "RGBA", "PA"))
def test_large_bitmap(mode, mask_mode):
    a, b = pair(mode, (1500, 900))
    ma, mb = pair(mask_mode, (1501, 903), 2)
    for im, m, module in ((a, ma, RealImage), (b, mb, OurImage)):
        module.core.draw(im.im, 0).draw_bitmap((-3, 5), m.im, 0x7F123456)
    same(a, b)


def test_odd_bitmap_arguments():
    a, b = pair("RGB", (30, 30))
    ma, mb = pair("L", (9, 9))
    for xy in BAD_XY:
        if hasattr(xy, "send"):
            continue
        r, o = outcome(RealImage.core.draw(a.im, 0).draw_bitmap, xy, ma.im, 5), outcome(OurImage.core.draw(b.im, 0).draw_bitmap, xy, mb.im, 5)
        assert r == o, xy
        same(a, b, repr(xy))
    for ink in BAD_INT:
        r, o = outcome(RealImage.core.draw(a.im, 0).draw_bitmap, (1, 1), ma.im, ink), outcome(OurImage.core.draw(b.im, 0).draw_bitmap, (1, 1), mb.im, ink)
        assert r == o, ink


@pytest.mark.parametrize("mode", ("1", "L", "RGB", "RGBA", "I;16", "P"))
def test_image_draw_api(mode):
    r = random.Random(mode)
    a, b = pair(mode, (120, 90))
    for draw_mode in (None, "RGBA") if mode == "RGB" else (None,):
        da, db = RealDraw.Draw(a, draw_mode), OurDraw.Draw(b, draw_mode)
        for i in range(60):
            c = tuple(r.randrange(256) for _ in range(4 if draw_mode or mode == "RGBA" else 3)) if mode in ("RGB", "RGBA") else r.randrange(256)
            x, y, s = r.randrange(-20, 110), r.randrange(-20, 80), r.randrange(1, 60)
            corners = tuple(r.random() < 0.7 for _ in range(4))
            results = [outcome((lambda: d.rounded_rectangle((x, y, x + s, y + s // 2 + 3), i % 15, c, None if i % 2 else 9, i % 5, corners=corners),
                 lambda: d.regular_polygon((x, y, s), 3 + i % 7, i * 7, c, width=1 + i % 4),
                 lambda: d.line([(x, y), (s, x), (y, s), (x, y)], c, i % 9, joint="curve"),
                 lambda: d.circle((x, y), s / 3, c, width=i % 7),
                 lambda: d.pieslice((x, y, x + s, y + s), i * 11, i * 23, c, 5, i % 5))[i % 5]) for d in (da, db)]
            assert results[0] == results[1]
            same(a, b, f"step {i}")


@pytest.mark.parametrize("mode", ("1", "L", "RGB", "RGBA", "I;16"))
def test_text(mode):
    a, b = pair(mode, (200, 90))
    for im, draw, fonts in ((a, RealDraw, RealFont), (b, OurDraw, OurFont)):
        d = draw.Draw(im)
        for i, font in enumerate((fonts.load_default(), fonts.load_default_imagefont(), fonts.load_default(31))):
            d.text((5.3, 3 + 20 * i), "Hello, W\xf6rld", font=font)
            d.text((90, 10 + 20 * i), "two\nlines", font=font, align="right")
    same(a, b)


def test_bitmap_font():
    ra, rb = RealFont.load_default_imagefont().font, OurFont.load_default_imagefont().font
    for text in ("", "A", "hello world", "".join(map(chr, range(256))), b"\x00\xff", "x\u0100", 5, None):
        assert outcome(ra.getsize, text) == outcome(rb.getsize, text), text
        for mode in ("", "1", "L", "RGB", 7):
            x, y = outcome(ra.getmask, text, mode), outcome(rb.getmask, text, mode)
            if type(x) is tuple:
                assert x == y, (text, mode)
            else:
                assert (x.mode, x.size) == (y.mode, y.size)
                same(RealImage.Image()._new(x), OurImage.Image()._new(y), text)


def test_drawing_leaves_copies_alone():
    im = OurImage.new("RGB", (20, 20))
    d = OurDraw.Draw(im)
    d.line((0, 0, 9, 9), "red")
    kept = im.copy()
    before = kept.tobytes()
    d.line((9, 0, 0, 9), "blue")
    assert kept.tobytes() == before != im.tobytes()
