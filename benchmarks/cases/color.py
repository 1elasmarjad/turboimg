"""Colour conversions, lookup tables and quantisation."""
from bench import case, of_mode, photo


def convert(source, target, **kw):
    @case("color", f"convert {source}>{target}" + "".join(f" {k}={v}" for k, v in kw.items()), of_mode(source))
    def _(P, im):
        return im.convert(target, **kw)


for _s, _t in (("RGB", "L"), ("RGB", "RGBA"), ("RGBA", "RGB"), ("L", "RGB"), ("RGB", "RGB"), ("RGBA", "RGBa"),
               ("RGBa", "RGBA"), ("RGB", "YCbCr"), ("YCbCr", "RGB"), ("RGB", "HSV"), ("HSV", "RGB"), ("RGB", "CMYK"),
               ("CMYK", "RGB"), ("RGBA", "LA"), ("RGB", "I"), ("RGB", "F"), ("L", "I;16"), ("L", "F"), ("I", "L"), ("F", "L")):
    convert(_s, _t)
convert("L", "1")
convert("RGB", "1")
convert("L", "1", dither=0)
convert("RGB", "P")
convert("RGB", "P", dither=0)


def _paletted(P, size):
    import PIL.Image

    im = PIL.Image.frombytes("RGB", size, photo(P, size).tobytes()).quantize(256)
    new = P.Image.frombytes("P", size, im.tobytes())
    new.putpalette(im.getpalette())
    return new


for _t in ("RGB", "RGBA", "L"):
    case("color", f"convert P>{_t}", _paletted)(lambda P, im, t=_t: im.convert(t))


@case("color", "convert RGB>RGBA keyed")
def _(P, im):
    im.info["transparency"] = (1, 2, 3)
    try:
        return im.convert("RGBA")
    finally:
        del im.info["transparency"]


@case("color", "matrix RGB>RGB")
def _(P, im):
    return im.convert("RGB", (0.4, 0.3, 0.2, 5, 0.1, 0.8, 0.1, 0, 0.2, 0.2, 0.5, -3))


@case("color", "matrix RGB>L")
def _(P, im):
    return im.convert("L", (0.3, 0.6, 0.1, 0))


@case("color", "point L gamma", of_mode("L"))
def _(P, im):
    return im.point([min(255, int((i / 255) ** 0.45 * 255)) for i in range(256)])


@case("color", "point RGB one curve")
def _(P, im):
    return im.point([255 - i // 2 for i in range(256)] * 3)


@case("color", "point RGB three curves")
def _(P, im):
    return im.point([255 - i // 2 for i in range(256)] + [i // 2 for i in range(256)] + [255 - i for i in range(256)])


@case("color", "point I scale", of_mode("I"))
def _(P, im):
    return im.point(lambda x: x * 1.5 + 3)


@case("color", "point F scale", of_mode("F"))
def _(P, im):
    return im.point(lambda x: x * 1.5 + 3)
