"""GIF, TIFF, WebP and the small formats: one still image, in and out."""
import io

from bench import case, encoded, photo, photo_bytes


def load(P, data):
    im = P.Image.open(io.BytesIO(data))
    im.load()


def save(fmt, **opts):
    def run(P, im):
        out = io.BytesIO()
        im.save(out, fmt, **opts)
        return out

    return run


def paletted(P, size):
    return photo(P, size).quantize(256)


def as_mode(fmt, mode, **opts):
    """Like `encoded`, from another mode."""

    def setup(P, size):
        import PIL.Image

        im = PIL.Image.frombytes("RGB", size, photo_bytes(size))
        im = im.quantize(256) if mode == "P" else im.convert(mode)
        out = io.BytesIO()
        im.save(out, fmt, **opts)
        return out.getvalue()

    return setup


case("codecs", "gif open", as_mode("GIF", "P"))(load)
case("codecs", "gif save P", paletted)(save("GIF"))
for name, opts in {
    "raw": {}, "lzw": {"compression": "tiff_lzw"}, "deflate": {"compression": "tiff_adobe_deflate"},
    "packbits": {"compression": "packbits"},
}.items():
    case("codecs", f"tiff {name} open", encoded("TIFF", **opts))(load)
    case("codecs", f"tiff {name} save")(save("TIFF", **opts))
case("codecs", "tiff g4 open", as_mode("TIFF", "1", compression="group4"))(load)
case("codecs", "tiff g4 save", lambda P, s: photo(P, s, "1"))(save("TIFF", compression="group4"))
case("codecs", "webp lossy open", encoded("WEBP"))(load)
case("codecs", "webp lossy save")(save("WEBP"))
case("codecs", "webp lossless open", encoded("WEBP", lossless=True))(load)
case("codecs", "webp lossless save")(save("WEBP", lossless=True))
case("codecs", "tga rle open", encoded("TGA", compression="tga_rle"))(load)
case("codecs", "tga rle save")(save("TGA", compression="tga_rle"))
case("codecs", "pcx open", encoded("PCX"))(load)
case("codecs", "pcx save")(save("PCX"))
case("codecs", "sgi open", encoded("SGI"))(load)
case("codecs", "dds bc3 open", as_mode("DDS", "RGBA", pixel_format="DXT5"))(load)
case("codecs", "dds bc1 save", lambda P, s: photo(P, s, "RGBA"))(save("DDS", pixel_format="DXT1"))
case("codecs", "xbm open", as_mode("XBM", "1"))(load)
case("codecs", "xbm save", lambda P, s: photo(P, s, "1"))(save("XBM"))
case("codecs", "eps save")(save("EPS"))
