"""Drawing. Every case draws on an image it keeps, so making and copying images isn't timed. Tiny
shapes are drawn a hundred at a time, to stay well above the clock's resolution."""
import math
import random

from bench import case


def canvas(mode="RGB", draw_mode=None):
    def setup(P, size):
        im = P.Image.new(mode, size)
        return P.ImageDraw.Draw(im, draw_mode), size, P

    return setup


def star(size, points, seed=1):
    """A closed shape with many crossing edges."""
    r = random.Random(seed)
    w, h = size
    return [(r.uniform(0, w), r.uniform(0, h)) for _ in range(points)]


def ring(size, points):
    w, h = size
    return [(w / 2 + w * 0.48 * math.cos(i / points * math.tau), h / 2 + h * 0.48 * math.sin(i / points * math.tau))
            for i in range(points)]


def tiny(name, draw):
    @case("draw", f"100 tiny {name}", canvas())
    def _(P, x):
        d = x[0]
        for i in range(100):
            draw(d, i * 11 % 900, i * 7 % 500)


tiny("lines 10px", lambda d, x, y: d.line((x, y, x + 10, y + 4), (9, 99, 200)))
tiny("wide lines 10px", lambda d, x, y: d.line((x, y, x + 10, y + 4), (9, 99, 200), 3))
tiny("rectangles 10px", lambda d, x, y: d.rectangle((x, y, x + 10, y + 10), (9, 99, 200)))
tiny("outlined rectangles 10px", lambda d, x, y: d.rectangle((x, y, x + 10, y + 10), None, (9, 99, 200)))
tiny("ellipses 10px", lambda d, x, y: d.ellipse((x, y, x + 10, y + 10), (9, 99, 200)))
tiny("triangles 10px", lambda d, x, y: d.polygon(((x, y), (x + 10, y), (x + 5, y + 9)), (9, 99, 200)))
tiny("arcs 10px", lambda d, x, y: d.arc((x, y, x + 10, y + 10), 20, 200, (9, 99, 200)))
tiny("points", lambda d, x, y: d.point((x, y), (9, 99, 200)))


@case("draw", "line across RGB", canvas())
def _(P, x):
    d, (w, h), _ = x
    d.line((0, 0, w, h), (9, 99, 200))


@case("draw", "wide line across RGB", canvas())
def _(P, x):
    d, (w, h), _ = x
    d.line((0, 0, w, h), (9, 99, 200), 60)


@case("draw", "wide line across, blended", canvas("RGB", "RGBA"))
def _(P, x):
    d, (w, h), _ = x
    d.line((0, 0, w, h), (9, 99, 200, 90), 60)


@case("draw", "polyline 2000 points", lambda P, s: (*canvas()(P, s), ring(s, 2000)))
def _(P, x):
    x[0].line(x[3], (9, 99, 200))


@case("draw", "polyline 2000 points, width 6", lambda P, s: (*canvas()(P, s), ring(s, 2000)))
def _(P, x):
    x[0].line(x[3], (9, 99, 200), 6)


@case("draw", "100000 points", lambda P, s: (*canvas()(P, s), star(s, 100000)))
def _(P, x):
    x[0].point(x[3], (9, 99, 200))


for mode in ("L", "RGB", "I;16"):
    @case("draw", f"rectangle full {mode}", canvas(mode))
    def _(P, x):
        d, (w, h), _ = x
        d.rectangle((3, 3, w - 4, h - 4), 77)


@case("draw", "rectangle full, blended", canvas("RGB", "RGBA"))
def _(P, x):
    d, (w, h), _ = x
    d.rectangle((3, 3, w - 4, h - 4), (9, 99, 200, 90))


@case("draw", "rounded rectangle full", canvas())
def _(P, x):
    d, (w, h), _ = x
    d.rounded_rectangle((3, 3, w - 4, h - 4), 80, (9, 99, 200), (1, 2, 3), 9)


@case("draw", "ellipse full RGB", canvas())
def _(P, x):
    d, (w, h), _ = x
    d.ellipse((3, 3, w - 4, h - 4), (9, 99, 200))


@case("draw", "ellipse full, blended", canvas("RGB", "RGBA"))
def _(P, x):
    d, (w, h), _ = x
    d.ellipse((3, 3, w - 4, h - 4), (9, 99, 200, 90))


@case("draw", "ellipse outline, width 20", canvas())
def _(P, x):
    d, (w, h), _ = x
    d.ellipse((3, 3, w - 4, h - 4), None, (9, 99, 200), 20)


@case("draw", "arc, width 20", canvas())
def _(P, x):
    d, (w, h), _ = x
    d.arc((3, 3, w - 4, h - 4), 30, 290, (9, 99, 200), 20)


@case("draw", "pie slice full", canvas())
def _(P, x):
    d, (w, h), _ = x
    d.pieslice((3, 3, w - 4, h - 4), 30, 290, (9, 99, 200))


@case("draw", "chord full", canvas())
def _(P, x):
    d, (w, h), _ = x
    d.chord((3, 3, w - 4, h - 4), 30, 290, (9, 99, 200))


@case("draw", "triangle full RGB", canvas())
def _(P, x):
    d, (w, h), _ = x
    d.polygon([(0, 0), (w, h // 3), (w // 4, h)], (9, 99, 200))


@case("draw", "triangle full, blended", canvas("RGB", "RGBA"))
def _(P, x):
    d, (w, h), _ = x
    d.polygon([(0, 0), (w, h // 3), (w // 4, h)], (9, 99, 200, 90))


@case("draw", "polygon 1000 corners, convex", lambda P, s: (*canvas()(P, s), ring(s, 1000)))
def _(P, x):
    x[0].polygon(x[3], (9, 99, 200))


@case("draw", "polygon 300 corners, crossing", lambda P, s: (*canvas()(P, s), star(s, 300)))
def _(P, x):
    x[0].polygon(x[3], (9, 99, 200))


@case("draw", "polygon outline, width 9", lambda P, s: (*canvas()(P, s), star(s, 9)))
def _(P, x):
    x[0].polygon(x[3], None, (9, 99, 200), 9)


@case("draw", "bitmap full through L", lambda P, s: (*canvas()(P, s), P.Image.linear_gradient("L").resize(s)))
def _(P, x):
    x[0].bitmap((0, 0), x[3], (9, 99, 200))


def text(font, mode="RGB", draw_mode=None):
    def setup(P, size):
        return (*canvas(mode, draw_mode)(P, size), font(P))

    return setup


@case("draw", "text, bitmap font", text(lambda P: P.ImageFont.load_default_imagefont()))
def _(P, x):
    x[0].text((20, 20), "The quick brown fox jumps over the lazy dog", (9, 99, 200), x[3])


@case("draw", "text, FreeType 20px", text(lambda P: P.ImageFont.load_default(20)))
def _(P, x):
    x[0].text((20, 20), "The quick brown fox jumps over the lazy dog", (9, 99, 200), x[3])


@case("draw", "text, FreeType 200px", text(lambda P: P.ImageFont.load_default(200)))
def _(P, x):
    x[0].text((20, 20), "Quick fox", (9, 99, 200), x[3])


def path_of(P, size):
    from importlib import import_module

    return import_module(P.Image.__package__ + ".ImagePath"), star(size, 20000)


@case("draw", "path 20000 points: make, transform, bbox", path_of)
def _(P, x):
    p = x[0].Path(x[1])
    p.transform((1.5, 0.2, 3, -0.2, 1.5, 9))
    p.getbbox()


@case("draw", "path 20000 points: compact, tolist", path_of)
def _(P, x):
    p = x[0].Path(x[1])
    p.compact(40)
    p.tolist()
