"""JPEG decode and encode. Run with `--size 1920x1080` and `--size 4000x3000`."""
import io

from bench import case, encoded, of_mode, photo


def decode(name, **opts):
    @case("jpeg", f"decode {name}", encoded("JPEG", **opts))
    def _(P, data):
        im = P.Image.open(io.BytesIO(data))
        im.load()
        return im


decode("4:2:0 q75", quality=75)
decode("4:2:0 q92", quality=92)
decode("4:4:4 q90", quality=90, subsampling=0)
decode("4:2:2 q85", quality=85, subsampling=1)
decode("4:2:0 q75 restarts", quality=75, restart_marker_rows=1)
decode("progressive 4:2:0 q75", quality=75, progressive=True)
decode("progressive 4:4:4 q90", quality=90, subsampling=0, progressive=True)


def draft(scale):
    @case("jpeg", f"decode draft 1/{scale}", encoded("JPEG", quality=85))
    def _(P, data):
        im = P.Image.open(io.BytesIO(data))
        im.draft("RGB", (im.width // scale, im.height // scale))
        im.load()
        return im


draft(2)
draft(8)


@case("jpeg", "decode to grey", encoded("JPEG", quality=85))
def _(P, data):
    im = P.Image.open(io.BytesIO(data))
    im.draft("L", im.size)
    im.load()
    return im


def encode(name, setup=photo, **opts):
    @case("jpeg", f"encode {name}", setup)
    def _(P, im):
        im.save(io.BytesIO(), "JPEG", **opts)


encode("4:2:0 q75", quality=75)
encode("4:2:0 q92", quality=92)
encode("4:4:4 q90", quality=90, subsampling=0)
encode("4:2:0 q75 optimize", quality=75, optimize=True)
encode("4:2:0 q75 restarts", quality=75, restart_marker_rows=1)
encode("progressive 4:2:0 q75", quality=75, progressive=True)
encode("progressive 4:4:4 q90", quality=90, subsampling=0, progressive=True)
encode("grey q85", of_mode("L"), quality=85)
encode("CMYK q85", of_mode("CMYK"), quality=85)
