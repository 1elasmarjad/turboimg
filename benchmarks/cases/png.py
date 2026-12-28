"""PNG decode and encode: a photo and a screenshot-like drawing, in the modes PNG files use.

`python benchmarks/png_sizes.py` prints the file sizes these encodes produce.
"""
import functools
import io

from bench import case, photo_bytes

LEVELS = (1, 6, 9)
_ui: dict = {}


def ui_bytes(size) -> bytes:
    """A made-up desktop app: panels, text, icons and a gradient. Drawn by real Pillow, once per size."""
    if size not in _ui:
        import random

        from PIL import Image, ImageDraw, ImageFont

        w, h = size
        rnd = random.Random(5)
        im = Image.new("RGB", size, (246, 247, 249))
        d = ImageDraw.Draw(im)
        s = max(1, h // 540)
        font, bold = ImageFont.load_default(11 * s), ImageFont.load_default(16 * s)
        words = "turbo image engine layer export canvas filter preview render table merge window pixel stream".split()
        for y in range(48 * s):  # a gradient title bar
            d.line((0, y, w, y), fill=(40 + y // s, 90 + y // s, 200 - y // s))
        d.text((16 * s, 14 * s), "Dashboard - Overview", (255, 255, 255), bold)
        d.rectangle((0, 48 * s, 180 * s, h), fill=(32, 36, 44))
        for i, y in enumerate(range(64 * s, h - 20 * s, 28 * s)):
            if i == 2:
                d.rectangle((0, y - 6 * s, 180 * s, y + 20 * s), fill=(56, 96, 210))
            d.ellipse((14 * s, y, 26 * s, y + 12 * s), fill=tuple(rnd.randrange(80, 256) for _ in range(3)))
            d.text((36 * s, y), rnd.choice(words).title(), (214, 218, 226), font)
        cw, ch = 230 * s, 150 * s
        for x in range(196 * s, w - 40 * s, cw + 14 * s):
            for y in range(64 * s, h - 20 * s, ch + 14 * s):
                d.rounded_rectangle((x, y, x + cw, y + ch), 8 * s, (255, 255, 255), (222, 226, 232), s)
                d.text((x + 12 * s, y + 10 * s), rnd.choice(words).title(), (24, 28, 36), bold)
                if rnd.random() < 0.4:
                    for k in range(9):
                        t = rnd.randrange(10, 80) * s
                        d.rectangle((x + (14 + k * 23) * s, y + ch - 12 * s - t, x + (30 + k * 23) * s, y + ch - 12 * s),
                                    fill=(56, 96 + k * 12, 210))
                else:
                    for k in range(7):
                        line = " ".join(rnd.choice(words) for _ in range(5))
                        d.text((x + 12 * s, y + (36 + k * 15) * s), line, (90, 98, 112), font)
        _ui[size] = im.tobytes()
    return _ui[size]


SOURCES = {"photo": photo_bytes, "ui": ui_bytes}


@functools.lru_cache(maxsize=4)
def pixels(kind: str, size, mode: str):
    """The picture in `mode` as real Pillow made it: (bytes, palette)."""
    from PIL import Image

    im = Image.frombytes("RGB", size, SOURCES[kind](size))
    if mode == "RGBA":
        im = im.convert("RGBA")
        im.putalpha(Image.linear_gradient("L").resize(size))
    elif mode == "P":
        im = im.quantize(256, Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
    elif mode != "RGB":
        im = im.convert(mode)
    return im.tobytes(), im.getpalette() if mode == "P" else None


def picture(kind, mode):
    def setup(P, size):
        data, palette = pixels(kind, size, mode)
        im = P.Image.frombytes(mode, size, data)
        if palette:
            im.putpalette(palette)
        return im

    return setup


def file_of(kind, mode, level=6):
    """One file for both libraries, written by real Pillow."""

    def setup(P, size):
        from PIL import Image

        out = io.BytesIO()
        picture(kind, mode)(_Real(Image), size).save(out, "PNG", compress_level=level)
        return out.getvalue()

    return setup


class _Real:
    def __init__(self, image):
        self.Image = image


def decode(P, data):
    im = P.Image.open(io.BytesIO(data))
    im.load()
    return im


def encode(level):
    def run(P, im):
        out = io.BytesIO()
        im.save(out, "PNG", compress_level=level)
        return out

    return run


def reopen_ours(P, size):
    """A file our own encoder wrote, which our decoder can take apart in parallel."""
    import turboimg.Image

    out = io.BytesIO()
    picture("photo", "RGB")(_Real(turboimg.Image), size).save(out, "PNG")
    return out.getvalue()


for _kind in SOURCES:
    for _mode in ("RGB", "RGBA", "L", "P"):
        case("png", f"decode {_kind} {_mode}", file_of(_kind, _mode))(decode)
        for _level in LEVELS:
            case("png", f"encode {_kind} {_mode} level {_level}", picture(_kind, _mode))(encode(_level))
case("png", "decode photo RGB written by turboimg", reopen_ours)(decode)
