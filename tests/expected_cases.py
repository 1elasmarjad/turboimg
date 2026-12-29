"""Small operations on the pictures in tests/images. `python tests/expected_cases.py` writes tests/expected with the
real Pillow; tests/test_expected.py checks turboimg against those files and needs no Pillow."""
import io
import os

HERE = os.path.dirname(os.path.abspath(__file__))
IMAGES, EXPECTED = os.path.join(HERE, "images"), os.path.join(HERE, "expected")

OPEN = ["photo.jpg", "gray.jpg", "shapes.png", "palette.png", "gray16.png", "moving.gif", "photo.webp", "photo.tiff"]


def cases(package):
    """Name -> function returning an image, for `PIL` or `turboimg`."""
    from importlib import import_module

    Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageOps = (
        import_module(f"{package}.{n}") for n in ("Image", "ImageChops", "ImageDraw", "ImageEnhance", "ImageFilter", "ImageOps"))

    def load(name, frame=0):
        im = Image.open(os.path.join(IMAGES, name))
        im.seek(frame)
        im.load()
        return im

    def photo():
        return load("photo.jpg")

    def drawn():
        im = load("shapes.png")
        d = ImageDraw.Draw(im)
        d.ellipse((20, 10, 100, 80), outline="navy", width=5)
        d.polygon([(10, 100), (60, 60), (90, 110)], fill=(255, 0, 0, 128))
        d.line([(0, 0), (159, 119), (159, 0)], fill="green", width=3)
        d.rounded_rectangle((90, 40, 150, 90), 12, fill="gold", outline="black")
        return im

    def saved(im, kind, **options):
        out = io.BytesIO()
        im.save(out, kind, **options)
        return Image.open(out)

    F, R = Image.Resampling, Image.Transpose
    found = {f"open_{n.replace('.', '_')}": (lambda n=n: load(n)) for n in OPEN}
    found |= {f"resize_{f.name.lower()}": (lambda f=f: photo().resize((71, 53), f)) for f in F}
    found |= {f"turn_{t.name.lower()}": (lambda t=t: photo().transpose(t)) for t in R}
    found |= {
        "gif_frame_3": lambda: load("moving.gif", 3).convert("RGBA"),
        "enlarge": lambda: photo().resize((250, 190), F.LANCZOS),
        "resize_alpha": lambda: load("shapes.png").resize((60, 40), F.BICUBIC),
        "thumbnail": lambda: ImageOps.contain(photo(), (64, 64)),
        "rotate": lambda: photo().rotate(17, F.BICUBIC, expand=True, fillcolor="white"),
        "perspective": lambda: photo().transform((120, 90), Image.Transform.PERSPECTIVE, (1, .2, 3, .1, 1, 2, .001, .002), F.BILINEAR),
        "blur": lambda: photo().filter(ImageFilter.GaussianBlur(4)),
        "sharpen": lambda: photo().filter(ImageFilter.UnsharpMask(2, 150, 3)),
        "median": lambda: photo().filter(ImageFilter.MedianFilter(5)),
        "edges": lambda: photo().filter(ImageFilter.FIND_EDGES),
        "gray": lambda: photo().convert("L"),
        "dither": lambda: photo().convert("1"),
        "hsv": lambda: photo().convert("HSV").convert("RGB"),
        "cmyk": lambda: photo().convert("CMYK").convert("RGB"),
        "quantize": lambda: photo().quantize(16),
        "over": lambda: Image.alpha_composite(photo().convert("RGBA"), load("shapes.png")),
        "blend": lambda: Image.blend(photo(), ImageOps.mirror(photo()), 0.3),
        "multiply": lambda: ImageChops.multiply(photo(), ImageOps.flip(photo())),
        "equalize": lambda: ImageOps.equalize(photo()),
        "autocontrast": lambda: ImageOps.autocontrast(photo(), 2),
        "colour": lambda: ImageEnhance.Color(photo()).enhance(1.7),
        "drawn": drawn,
        "jpeg_again": lambda: saved(photo(), "JPEG", quality=60),
        "gif_again": lambda: saved(photo(), "GIF").convert("RGB"),
    }
    return found


def same_form(im):
    """What gets compared: modes that PNG can't hold go through one that can."""
    return im if im.mode in ("1", "L", "P", "RGB", "RGBA", "I;16", "LA") else im.convert("RGB")


def make_images():
    import random

    from PIL import Image, ImageDraw, ImageFilter

    w, h = 160, 120
    rng = random.Random(1)
    base = Image.merge("RGB", (Image.linear_gradient("L").resize((w, h)), Image.radial_gradient("L").resize((w, h)),
                               Image.effect_mandelbrot((w, h), (-2, -1.2, 1, 1.2), 50)))
    d = ImageDraw.Draw(base)
    for _ in range(25):
        x, y, r = rng.randrange(w), rng.randrange(h), rng.randrange(3, 22)
        d.ellipse((x - r, y - r, x + r, y + r), fill=tuple(rng.randrange(256) for _ in range(3)))
    base = base.filter(ImageFilter.GaussianBlur(0.8))
    shapes = Image.new("RGBA", (w, h))
    d = ImageDraw.Draw(shapes)
    for i in range(12):
        x, y = rng.randrange(w - 40), rng.randrange(h - 30)
        d.rectangle((x, y, x + 40, y + 30), fill=(*(rng.randrange(256) for _ in range(3)), rng.randrange(40, 256)))
    frames = [base.copy() for _ in range(5)]
    for i, f in enumerate(frames):
        ImageDraw.Draw(f).rectangle((10 + 25 * i, 40, 40 + 25 * i, 70), fill="white")
    at = lambda name: os.path.join(IMAGES, name)
    base.save(at("photo.jpg"), quality=88)
    base.convert("L").save(at("gray.jpg"), quality=75, progressive=True)
    shapes.save(at("shapes.png"))
    base.quantize(32).save(at("palette.png"))
    Image.linear_gradient("L").resize((64, 48)).convert("I").point(lambda v: v * 257).convert("I;16").save(at("gray16.png"))
    frames[0].save(at("moving.gif"), save_all=True, append_images=frames[1:], duration=80, loop=0)
    base.save(at("photo.webp"), lossless=True, method=0)
    base.save(at("photo.tiff"), compression="tiff_lzw")


if __name__ == "__main__":
    make_images()
    for name, run in cases("PIL").items():
        same_form(run()).save(os.path.join(EXPECTED, name + ".png"), optimize=True)
