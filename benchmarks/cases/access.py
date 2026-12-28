"""Pixel access, paste, bands, palettes, raw bytes, and the ways in and out of numpy and Arrow."""
from bench import case, of_mode, photo, photo_bytes

try:
    import numpy as np
except ImportError:
    np = None


def pair(mode, mask=None):
    """An image to paste onto, one to paste, and a gradient mask."""

    def setup(P, size):
        im = photo(P, size, mode)
        other = im.transpose(P.Image.Transpose.FLIP_LEFT_RIGHT)
        if mask is None:
            return im, other, None
        m = P.Image.linear_gradient("L").resize(size)
        if mask == "1":
            m = m.convert("1")
        elif mask != "L":
            m = photo(P, size, "RGBA")
        if mask == "RGBa":
            m = m.convert("RGBa")
        return im, other, m

    return setup


def raw(mode):
    return lambda P, size: (size, photo(P, size, mode).tobytes())


for _mode in ("L", "RGB", "RGBA", "LA", "I;16", "1", "CMYK"):

    @case("access", f"tobytes {_mode}", of_mode(_mode))
    def _(P, im):
        return im.tobytes()

    @case("access", f"frombytes {_mode}", raw(_mode))
    def _(P, x, mode=_mode):
        return P.Image.frombytes(mode, *x)


for _raw in ("BGR", "RGBX", "BGRX", "RGB;L"):

    @case("access", f"tobytes RGB as {_raw}")
    def _(P, im, rawmode=_raw):
        return im.tobytes("raw", rawmode)


for _raw, _n in (("BGR", 3), ("BGRX", 4), ("BGR;16", 2), ("RGB;16B", 6), ("RGB;L", 3)):

    @case("access", f"frombytes RGB from {_raw}", lambda P, size, n=_n: (size, (photo_bytes(size) * 2)[: size[0] * size[1] * n]))
    def _(P, x, rawmode=_raw):
        return P.Image.frombytes("RGB", *x, "raw", rawmode)


for _mode in ("L", "RGB", "RGBA"):

    @case("access", f"numpy asarray {_mode}", of_mode(_mode))
    def _(P, im):
        return np.asarray(im)

    @case("access", f"numpy fromarray {_mode}", lambda P, size, mode=_mode: np.array(photo(P, size, mode)))
    def _(P, a):
        return P.Image.fromarray(a)

    @case("access", f"paste {_mode}", pair(_mode))
    def _(P, x):
        x[0].paste(x[1], (0, 0))

    @case("access", f"paste {_mode} at (40, 30)", pair(_mode))
    def _(P, x):
        x[0].paste(x[1], (40, 30))

    for _mask in ("L", "1", "RGBA"):

        @case("access", f"paste {_mode} mask {_mask}", pair(_mode, _mask))
        def _(P, x):
            x[0].paste(x[1], (0, 0), x[2])

    @case("access", f"paste colour {_mode}", of_mode(_mode))
    def _(P, im, colour={"L": 7, "RGB": (1, 2, 3), "RGBA": (1, 2, 3, 4)}[_mode]):
        im.paste(colour, (0, 0, *im.size))

    @case("access", f"paste colour {_mode} mask L", pair(_mode, "L"))
    def _(P, x, colour={"L": 7, "RGB": (1, 2, 3), "RGBA": (1, 2, 3, 4)}[_mode]):
        x[0].paste(colour, (0, 0), x[2])

    @case("access", f"crop centre {_mode}", of_mode(_mode))
    def _(P, im):
        w, h = im.size
        return im.crop((w // 8, h // 8, w * 7 // 8, h * 7 // 8))

    @case("access", f"new {_mode}", lambda P, size, mode=_mode: (mode, size))
    def _(P, x):
        return P.Image.new(*x)


@case("access", "paste RGBA mask RGBa", pair("RGBA", "RGBa"))
def _(P, x):
    x[0].paste(x[1], (0, 0), x[2])


@case("access", "new RGB coloured", lambda P, size: size)
def _(P, size):
    return P.Image.new("RGB", size, (9, 8, 7))


@case("access", "crop 64x64 RGB")
def _(P, im):
    return im.crop((100, 100, 164, 164))


@case("access", "crop off the edges RGB")
def _(P, im):
    return im.crop((-20, -20, im.width + 20, im.height + 20))


@case("access", "crop middle rows RGB")
def _(P, im):
    return im.crop((0, 100, im.width, im.height - 100))


@case("access", "copy, then write a pixel RGB")
def _(P, im):
    c = im.copy()
    c.putpixel((0, 0), (1, 2, 3))
    return c


@case("access", "offset RGB")
def _(P, im):
    return P.ImageChops.offset(im, 100, 50)


for _mode in ("LA", "RGB", "RGBA"):

    @case("access", f"split {_mode}", of_mode(_mode))
    def _(P, im):
        return im.split()

    @case("access", f"merge {_mode}", lambda P, size, mode=_mode: (mode, photo(P, size, mode).split()))
    def _(P, x):
        return P.Image.merge(*x)


@case("access", "getchannel RGB")
def _(P, im):
    return im.getchannel(1)


@case("access", "putalpha RGB", lambda P, size: (photo(P, size), photo(P, size, "L")))
def _(P, x):
    im = x[0].copy()
    im.putalpha(x[1])
    return im


@case("access", "putalpha 128 RGB")
def _(P, im):
    im = im.copy()
    im.putalpha(128)
    return im


@case("access", "fromarrow RGB")
def _(P, im):
    return P.Image.fromarrow(im, "RGB", im.size)


@case("access", "pickle state RGB")
def _(P, im):
    return im.__getstate__()


# -- one pixel at a time, a thousand to the round ----------------------------

SPOTS = [(x, y) for y in range(20) for x in range(50)]

for _mode in ("L", "RGB", "RGBA", "I;16"):

    @case("access", f"1000 reads px[x, y] {_mode}", of_mode(_mode))
    def _(P, im):
        px = im.load()
        for xy in SPOTS:
            px[xy]

    @case("access", f"1000 writes px[x, y] {_mode}", of_mode(_mode))
    def _(P, im, colour={"RGB": (1, 2, 3), "RGBA": (1, 2, 3, 4)}.get(_mode, 7)):
        px = im.load()
        for xy in SPOTS:
            px[xy] = colour

    @case("access", f"1000 getpixel {_mode}", of_mode(_mode))
    def _(P, im):
        get = im.getpixel
        for xy in SPOTS:
            get(xy)

    @case("access", f"1000 putpixel {_mode}", of_mode(_mode))
    def _(P, im, colour={"RGB": (1, 2, 3), "RGBA": (1, 2, 3, 4)}.get(_mode, 7)):
        put = im.putpixel
        for xy in SPOTS:
            put(xy, colour)


def pixels(mode):
    def setup(P, size):
        im = photo(P, size, mode).crop((0, 0, 512, 512))
        return im, list(im.im)

    return setup


for _mode in ("L", "RGB", "RGBA", "F"):

    @case("access", f"list of 512x512 pixels {_mode}", pixels(_mode))
    def _(P, x):
        return list(x[0].im)

    @case("access", f"putdata 512x512 {_mode}", pixels(_mode))
    def _(P, x):
        x[0].putdata(x[1])


@case("access", "putdata scaled 512x512 L", pixels("L"))
def _(P, x):
    x[0].putdata(x[1], 0.5, 10)


@case("access", "putpalette + getpalette", of_mode("L"))
def _(P, im, table=bytes(range(256)) * 3):
    im = im.copy()
    im.putpalette(table)
    return im.getpalette()
