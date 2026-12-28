"""Chops, blending, statistics, ImageMath and ImageMorph."""
from bench import case, of_mode, photo


def two(mode):
    """The photo and its mirror image."""

    def setup(P, size):
        im = photo(P, size, mode)
        return im, im.transpose(P.Image.Transpose.FLIP_LEFT_RIGHT)

    return setup


def chop(name, label=None, mode="RGB", args=()):
    @case("stats", f"chop {label or name} {mode}", two(mode))
    def _(P, x):
        return getattr(P.ImageChops, name)(*x, *args)


for _name in ("lighter", "difference", "multiply", "screen", "soft_light", "hard_light", "overlay", "add", "subtract_modulo"):
    chop(_name)
chop("add", "add scaled", args=(2.0, 10))
chop("subtract", "subtract offset", args=(1.0, 128))
chop("logical_and", mode="1")
chop("multiply", mode="L")


@case("stats", "blend 0.5 RGB", two("RGB"))
def _(P, x):
    return P.Image.blend(*x, 0.5)


@case("stats", "blend 0.3 RGB", two("RGB"))
def _(P, x):
    return P.Image.blend(*x, 0.3)


@case("stats", "blend 1.7 RGB", two("RGB"))
def _(P, x):
    return P.Image.blend(*x, 1.7)


@case("stats", "alpha_composite RGBA", two("RGBA"))
def _(P, x):
    return P.Image.alpha_composite(*x)


def over_opaque(P, size):
    a, b = two("RGBA")(P, size)
    a.putalpha(255)
    return a, b


@case("stats", "alpha_composite on opaque", over_opaque)
def _(P, x):
    return P.Image.alpha_composite(*x)


# -- statistics ---------------------------------------------------------------------------------
def method(name, mode, *args, label=None, setup=None):
    @case("stats", f"{label or name} {mode}", setup or of_mode(mode))
    def _(P, im):
        return getattr(im, name)(*args)


def framed(mode):
    """A photo in a wide black frame, so the box has to be found."""

    def setup(P, size):
        w, h = size
        out = P.Image.new(mode, size)
        out.paste(photo(P, (w // 2, h // 2), mode), (w // 4, h // 4))
        return out

    return setup


def flat(P, size):
    """A few dozen colours, like a screenshot or a chart."""
    return photo(P, size, "L").point(lambda v: v & 0xF8).convert("RGB")


for _mode in ("L", "RGB", "RGBA", "F"):
    method("histogram", _mode)


@case("stats", "histogram RGB masked", lambda P, size: (photo(P, size), photo(P, size, "L").point(lambda v: 255 if v > 128 else 0)))
def _(P, x):
    return x[0].histogram(x[1])


method("entropy", "RGB")
method("getextrema", "RGB")
method("getextrema", "I")
method("getextrema", "F")
method("getextrema", "L", label="getextrema dull", setup=lambda P, size: photo(P, size, "L").point(lambda v: v // 2 + 9))
method("getbbox", "RGB")
method("getbbox", "RGB", label="getbbox framed", setup=framed("RGB"))
method("getbbox", "L", label="getbbox empty", setup=lambda P, size: P.Image.new("L", size))
method("getprojection", "RGB")
method("getprojection", "L", label="getprojection framed", setup=framed("L"))
method("getcolors", "RGB", label="getcolors over the limit")
method("getcolors", "RGB", label="getcolors flat", setup=flat)
method("getcolors", "RGB", 1 << 24, label="getcolors all")


@case("stats", "ImageStat mean and stddev RGB")
def _(P, im):
    s = P.ImageStat.Stat(im)
    return s.mean, s.stddev


# -- generated images -----------------------------------------------------------------------------
@case("stats", "effect_mandelbrot", lambda P, size: size)
def _(P, size):
    return P.Image.effect_mandelbrot(size, (-3, -2.5, 2, 2.5), 100)


@case("stats", "effect_noise", lambda P, size: size)
def _(P, size):
    return P.Image.effect_noise(size, 50)


method("effect_spread", "RGB", 20)
method("effect_spread", "L", 20)


# turboimg draws a gradient once per process and then hands out copies, so these two time the copy.
@case("stats", "linear_gradient L, repeated", lambda P, size: None)
def _(P, _none):
    return P.Image.linear_gradient("L")


@case("stats", "radial_gradient L, repeated", lambda P, size: None)
def _(P, _none):
    return P.Image.radial_gradient("L")


# -- ImageMath ------------------------------------------------------------------------------------
def math(label, expression, modes="LL"):
    def setup(P, size):
        im = photo(P, size, "L")
        ims = im, im.transpose(P.Image.Transpose.FLIP_LEFT_RIGHT)
        return {n: x.convert(m) for n, x, m in zip("ab", ims, modes)}

    @case("stats", f"math {label}", setup)
    def _(P, x):
        return P.ImageMath.lambda_eval(expression, **x)


math("a + b, I", lambda v: v["a"] + v["b"], "II")
math("a * b, F", lambda v: v["a"] * v["b"], "FF")
math("average of two L", lambda v: v["convert"]((v["a"] + v["b"]) / 2, "L"))
math("threshold", lambda v: v["convert"]((v["a"] > 100) * 255, "L"))
math("weighted, float", lambda v: v["convert"](v["float"](v["a"]) * 0.7 + v["float"](v["b"]) * 0.3, "L"))
math("gamma", lambda v: v["convert"]((v["float"](v["a"]) / 255) ** 2.2 * 255, "L"))
math("a / b, I", lambda v: v["a"] / v["b"], "II")
math("a % 7, F", lambda v: v["a"] % 7, "FF")
math("a ** 2, I", lambda v: v["a"] ** 2, "II")


# -- ImageMorph -----------------------------------------------------------------------------------
def morph(label, setup, run):
    @case("stats", f"morph {label}", lambda P, size: (P.ImageMorph.MorphOp(op_name="edge"), setup(P, size)))
    def _(P, x):
        return run(*x)


def shapes(P, size):
    """Black and white with solid areas, as morphology usually sees."""
    return photo(P, size, "L").point(lambda v: 255 if v > 128 else 0).convert("1")


morph("apply", shapes, lambda op, im: op.apply(im))
morph("match", shapes, lambda op, im: op.match(im))
morph("get_on_pixels", shapes, lambda op, im: op.get_on_pixels(im))
