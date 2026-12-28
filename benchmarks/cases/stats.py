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
