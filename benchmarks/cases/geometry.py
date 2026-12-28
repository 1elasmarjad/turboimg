"""resize, reduce, transpose and transform."""
from bench import case, of_mode


def resized(name, scale, how, mode="RGB", **opts):
    @case("geometry", f"resize {name} {how} {mode}", of_mode(mode))
    def _(P, im):
        w, h = im.size
        size = scale if isinstance(scale, tuple) else (round(w * scale), round(h * scale))
        return im.resize(size, P.Image.Resampling[how], **opts)


HOW = ("NEAREST", "BOX", "BILINEAR", "HAMMING", "BICUBIC", "LANCZOS", "MKS2013", "MKS2021")
for _how in HOW:
    resized("half", 0.5, _how)
for _how in HOW:
    resized("to 256x144", (256, 144), _how)
for _how in HOW:
    resized("2x", 2, _how)
resized("to 1280x720", (1280, 720), "BICUBIC")
resized("to 1280x720", (1280, 720), "LANCZOS")
resized("quarter", 0.25, "BOX")
resized("eighth", 0.125, "BOX")
resized("half box=", 0.5, "BICUBIC", box=(3.5, 2.25, 1500.75, 1000.5))
for _mode in ("RGBA", "L", "LA", "I", "F", "I;16"):
    resized("half", 0.5, "BICUBIC", _mode)
resized("2x", 2, "BICUBIC", "L")


@case("geometry", "resize 64x64 to 32x32 BICUBIC", lambda P, size: of_mode("RGB")(P, (64, 64)))
def _(P, im):
    return im.resize((32, 32), P.Image.Resampling.BICUBIC)


@case("geometry", "thumbnail 256")
def _(P, im):
    im = im.copy()
    im.thumbnail((256, 256))
    return im


@case("geometry", "thumbnail 1024")
def _(P, im):
    im = im.copy()
    im.thumbnail((1024, 1024))
    return im


def reduced(factor, mode="RGB"):
    @case("geometry", f"reduce {factor} {mode}", of_mode(mode))
    def _(P, im):
        return im.reduce(factor)


for _f in (2, 3, 4, 5, 8, (3, 2), (7, 5), 16):
    reduced(_f)
for _mode in ("L", "RGBA", "F", "I"):
    reduced(2, _mode)
reduced(4, "L")


def transposed(name, mode):
    @case("geometry", f"transpose {name} {mode}", of_mode(mode))
    def _(P, im):
        return im.transpose(P.Image.Transpose[name])


for _name in ("FLIP_LEFT_RIGHT", "FLIP_TOP_BOTTOM", "ROTATE_90", "ROTATE_180", "ROTATE_270", "TRANSPOSE", "TRANSVERSE"):
    transposed(_name, "RGB")
transposed("ROTATE_90", "L")
transposed("ROTATE_90", "I;16")
transposed("FLIP_LEFT_RIGHT", "L")


def rotated(how, mode="RGB", **opts):
    @case("geometry", f"rotate 17 {how} {mode}{' expand' if opts else ''}", of_mode(mode))
    def _(P, im):
        return im.rotate(17, P.Image.Resampling[how], **opts)


for _how in ("NEAREST", "BILINEAR", "BICUBIC"):
    rotated(_how)
rotated("BICUBIC", expand=True)
rotated("BILINEAR", "L")
rotated("BICUBIC", "L")
rotated("BICUBIC", "RGBA")
rotated("BILINEAR", "F")


def warped(kind, how, data):
    @case("geometry", f"{kind.lower()} {how}")
    def _(P, im):
        return im.transform(im.size, P.Image.Transform[kind], data(*im.size), P.Image.Resampling[how])


for _how in ("NEAREST", "BILINEAR", "BICUBIC"):
    warped("PERSPECTIVE", _how, lambda w, h: (1.05, 0.12, -40, 0.04, 1.1, -25, 6e-5, 9e-5))
warped("QUAD", "BILINEAR", lambda w, h: (30, 20, 80, h - 60, w - 10, h - 5, w - 200, 70))
warped("EXTENT", "BILINEAR", lambda w, h: (100.5, 80.25, w - 130.5, h - 90.75))


@case("geometry", "rotate 0")
def _(P, im):
    return im.rotate(0)


@case("geometry", "resize to the same size")
def _(P, im):
    return im.resize(im.size)
