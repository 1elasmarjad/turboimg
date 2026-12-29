"""JPEG 2000 reading and writing against the installed Pillow.

Some options make Pillow's encoder abort the process or write past a buffer, so the options here are the
ones it survives. Both sides start from the same raw pixels.
"""
from __future__ import annotations

import glob
import io
import os
import random
import warnings

import numpy as np
import PIL.features
import PIL.Image as RealImage
import PIL.Jpeg2KImagePlugin as RealJ2k
import pytest
import turboimg.features
import turboimg.Image as OurImage
import turboimg.Jpeg2KImagePlugin as OurJ2k

if not PIL.features.check("jpg_2000"):
    pytest.skip("this Pillow has no OpenJPEG", allow_module_level=True)

ROOT = os.path.join(os.environ.get("PILLOW_SRC", os.path.expanduser("~/ti/pillow-src")), "Tests", "images")
FILES = sorted(f for e in ("jp2", "j2k", "jpx", "jpf", "j2c") for f in glob.glob(f"{ROOT}/**/*.{e}", recursive=True))
MODES = ("L", "LA", "I;16", "RGB", "RGBA", "CMYK", "YCbCr")
SIZES = ((1, 1), (3, 2), (1, 40), (37, 1), (97, 131), (301, 259))
CHANNELS = {"L": 1, "LA": 2, "I;16": 1, "RGB": 3, "RGBA": 4, "CMYK": 4, "YCbCr": 3}

EXACT = {
    "plain": {},
    "tiles": {"tile_size": (64, 48)},
    "offsets": {"tile_size": (64, 64), "offset": (40, 34), "tile_offset": (32, 32)},
    "small blocks": {"codeblock_size": (16, 64), "precinct_size": (64, 64)},
    "one level": {"num_resolutions": 1},
    "colour transform": {"mct": 1},
    "bare codestream": {"no_jp2": True},
    "signed": {"signed": True},
    "packet lengths": {"plt": True},
}
LOSSY = {
    "9/7": {"irreversible": True},
    "rates": {"quality_mode": "rates", "quality_layers": [40, 20, 5]},
    "9/7 rates": {"irreversible": True, "mct": 1, "quality_layers": [30, 10]},
    "dB": {"quality_mode": "dB", "quality_layers": [25, 35]},
    "9/7 dB": {"irreversible": True, "quality_mode": "dB", "quality_layers": [30, 45]},
    "9/7 tiles": {"irreversible": True, "tile_size": (100, 90), "quality_layers": [12]},
}
ORDERS = {
    order: {"progression": order, "quality_layers": [20, 8, 1], "precinct_size": (32, 32), "codeblock_size": (16, 16),
            "tile_size": (90, 70)}
    for order in ("LRCP", "RLCP", "RPCL", "PCRL", "CPRL")
}
OPTIONS = {**EXACT, **LOSSY, **ORDERS}


def picture(mode, size, seed=0) -> bytes:
    """Slopes, waves and a little noise: random pixels alone would leave most coding paths unused."""
    w, h = size
    y, x = np.mgrid[0:h, 0:w]
    rng = np.random.default_rng([seed, w, h])
    top = 65535 if mode == "I;16" else 255
    planes = []
    for c in range(CHANNELS[mode]):
        a = (x * (c + 1) + y * 2 + 40 * c) % 256 / 256 * 0.6 + 0.2 * np.sin(x * y / 90 + c) + rng.normal(0.2, 0.02, (h, w))
        planes.append((np.clip(a, 0, 1) * top).astype("<u2" if mode == "I;16" else np.uint8))
    return np.stack(planes, -1).tobytes()


def corrupts(size, options) -> bool:
    """Whether OpenJPEG 2.5.4 writes past a buffer for this file, which makes Pillow's bytes a matter of
    luck: some resolution of a tile has no columns or no rows and starts at an odd place."""
    for axis in (0, 1):
        start, corner = (options.get(k, (0, 0))[axis] for k in ("offset", "tile_offset"))
        end = start + size[axis]
        for x in range(corner, end, options.get("tile_size", (end, end))[axis]):
            for level in range(options.get("num_resolutions", 6)):
                a, b = (-(-v >> level) for v in (max(x, start), min(x + options.get("tile_size", (end, end))[axis], end)))
                if a == b and a % 2:
                    return True
    return False


def saved(image, mode, size, **options):
    """The file, or the error."""
    out = io.BytesIO()
    try:
        image.frombytes(mode, size, picture(mode, size)).save(out, "JPEG2000", **options)
    except Exception as e:
        return type(e).__name__, str(e)
    return out.getvalue()


def outcome(plugin, source, reduce=None, layers=None):
    """Everything a caller can see of opening and loading a file."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            im = plugin.Jpeg2KImageFile(io.BytesIO(source) if isinstance(source, bytes) else source)
            if reduce is not None:
                im.reduce = reduce
            if layers is not None:
                im.layers = layers
            im.load()
    except Exception as e:
        return type(e).__name__, str(e).split(" at 0x")[0]
    palette = im.palette.tobytes() if im.mode == "P" else None
    return im.mode, im.size, im.tobytes(), palette, repr(im.info), im.custom_mimetype


def agree(source, what="", **how):
    a, b = outcome(RealJ2k, source, **how), outcome(OurJ2k, source, **how)
    assert len(a) == len(b) and a[:2] == b[:2], (what, how, a[:2], b[:2])
    assert a == b, (what, how)


def test_features():
    assert turboimg.features.check("jpg_2000")
    assert turboimg.features.version("jpg_2000") == PIL.features.version("jpg_2000")


@pytest.mark.parametrize("path", FILES, ids=[os.path.relpath(f, ROOT) for f in FILES])
def test_reads_every_file(path):
    for reduce in (None, 1, 2, 3, 7):
        agree(path, path, reduce=reduce)
    agree(path, path, layers=1)


@pytest.mark.parametrize("name", OPTIONS)
@pytest.mark.parametrize("mode", MODES)
def test_reads_and_writes_as_pillow(mode, name):
    options = OPTIONS[name]
    sizes = [s for s in SIZES if not corrupts(s, options)]
    assert max(sizes) > (90, 90)
    for size in sizes:
        theirs, mine = saved(RealImage, mode, size, **options), saved(OurImage, mode, size, **options)
        assert mine == theirs, (size, theirs[:2] if isinstance(theirs, tuple) else len(theirs))
        if isinstance(theirs, tuple):
            continue
        for reduce in (None, 1, 2, 6):
            agree(theirs, size, reduce=reduce)
        for layers in range(1, len(options.get("quality_layers", ())) + 1):
            agree(theirs, size, layers=layers)


@pytest.mark.parametrize("name", [n for n in EXACT if n != "signed"])
@pytest.mark.parametrize("mode", ("L", "LA", "I;16", "RGB", "RGBA"))
def test_exact_files_give_the_pixels_back(mode, name):
    """Without `signed`, which Pillow doesn't undo when it reads the file. Nor does it read more than one
    tile of 16-bit pixels right."""
    if mode == "I;16" and "tile_size" in EXACT[name]:
        pytest.skip("Pillow loses these pixels too")
    for size in SIZES:
        data = saved(OurImage, mode, size, **EXACT[name])
        assert isinstance(data, bytes)
        assert OurImage.open(io.BytesIO(data)).tobytes() == picture(mode, size)


def test_a_large_picture_takes_every_thread():
    size = (1500, 1100)
    for options in ({}, {"irreversible": True, "mct": 1, "quality_layers": [20]}, {"tile_size": (256, 256)}):
        theirs = saved(RealImage, "RGB", size, **options)
        assert saved(OurImage, "RGB", size, **options) == theirs
        agree(theirs, options)
        agree(theirs, options, reduce=2)


@pytest.mark.parametrize("options", (
    {"progression": "XYZ"}, {"cinema_mode": "no such"}, {"quality_mode": "x", "quality_layers": [1]},
    {"tile_size": (10, 10), "tile_offset": (50, 50)}, {"tile_size": (10, 10), "offset": (50, 50)},
    {"comment": "x" * 65532}, {"comment": "words"}, {"comment": b"bytes"}, {"quality_layers": "ab"},
    {"quality_layers": 5}, {"tile_size": 5},
), ids=lambda o: repr(o)[:40])
def test_odd_options(options):
    assert saved(OurImage, "RGB", (40, 30), **options) == saved(RealImage, "RGB", (40, 30), **options)


@pytest.mark.parametrize("mode", ("1", "P", "F", "I", "HSV", "LAB", "PA"))
def test_modes_that_cannot_be_written(mode):
    results = []
    for image in (RealImage, OurImage):
        try:
            image.new(mode, (9, 7)).save(out := io.BytesIO(), "JPEG2000")
            results.append(out.getvalue())
        except Exception as e:
            results.append((type(e).__name__, str(e)))
    assert results[0] == results[1]


@pytest.mark.parametrize("seed", range(40))
def test_cut_files_fail_the_same(seed):
    rng = random.Random(seed)
    options = rng.choice(list(OPTIONS.values()))
    data = saved(RealImage, rng.choice(MODES), (97, 131), **options)
    assert isinstance(data, bytes)
    for _ in range(6):
        agree(data[:rng.randrange(len(data))], options)
