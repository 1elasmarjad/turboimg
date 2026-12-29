"""Several steps in a row, the way programs use them. The planner merges what it can."""
from bench import case, photo


def rgba(P, size):
    return photo(P, size, "RGBA")


@case("chains", "brightness", photo)
def brightness(P, im):
    return P.ImageEnhance.Brightness(im).enhance(1.3)


@case("chains", "brightness RGBA", rgba)
def brightness_rgba(P, im):
    return P.ImageEnhance.Brightness(im).enhance(1.3)


@case("chains", "brightness, contrast, invert", photo)
def tone(P, im):
    im = P.ImageEnhance.Brightness(im).enhance(1.2)
    return P.ImageOps.invert(P.ImageEnhance.Contrast(im).enhance(1.4))


@case("chains", "posterize, solarize, tint", photo)
def poster(P, im):
    im = P.ImageOps.solarize(P.ImageOps.posterize(im, 4), 100)
    return P.ImageChops.multiply(im, P.Image.new("RGB", im.size, (255, 220, 180)))


@case("chains", "gamma, fade to white", photo)
def fade(P, im):
    im = im.point([round(255 * (i / 255) ** 0.8) for i in range(256)] * 3)
    return P.Image.blend(im, P.Image.new("RGB", im.size, "white"), 0.35)


@case("chains", "glow", photo)
def glow(P, im):
    if P.name == "turboimg":
        from turboimg.effects import glow

        return glow(im, 12)
    return P.ImageChops.screen(im, im.filter(P.ImageFilter.GaussianBlur(12)))
