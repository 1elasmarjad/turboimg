"""TIFF through `libtiff_decoder` and `libtiff_encoder`: every fixture, damaged ones too, and whole
files written with every compression and the tags people set."""
import glob
import io
import os
import random
import struct
import sys

import PIL.Image as RI
import PIL.TiffImagePlugin as RT
import pytest
import turboimg.Image as OI
import turboimg.TiffImagePlugin as OT

IMAGES = os.path.join(os.environ["PILLOW_SRC"], "Tests", "images")


def tiffs():
    for path in sorted(glob.glob(os.path.join(IMAGES, "**", "*"), recursive=True)):
        if os.path.isfile(path):
            with open(path, "rb") as f:
                if f.read(2) in (b"II", b"MM"):
                    yield os.path.relpath(path, IMAGES)


def outcome(module, data, frame, path=None):
    try:
        with module.open(path or io.BytesIO(data)) as im:
            if im.format != "TIFF":
                return None
            im.seek(frame)
            # The tile loader alone: turning the image upright afterwards is the geometry code's work.
            im.load()
            return im.mode, im.size, im.tobytes()
    except EOFError:
        return None
    except Exception as e:
        return type(e).__name__, str(e).split(" <")[0]


@pytest.fixture(params=[False, True], ids=["plain", "forced"])
def libtiff(request, monkeypatch):
    for module in (RT, OT):
        monkeypatch.setattr(module, "READ_LIBTIFF", request.param)


@pytest.mark.filterwarnings("ignore")
@pytest.mark.parametrize("name", tiffs())
def test_decode(name, libtiff):
    path = os.path.join(IMAGES, name)
    with open(path, "rb") as f:
        data = f.read()
    for frame in range(4):
        want = outcome(RI, data, frame)
        if want is None:
            break
        assert outcome(OI, data, frame) == want
    assert outcome(OI, data, 0, path) == outcome(RI, data, 0, path)


@pytest.mark.filterwarnings("ignore")
@pytest.mark.parametrize("compression", ["tiff_lzw", "tiff_adobe_deflate", "packbits", "group3", "group4", "tiff_ccitt"])
def test_decode_damaged(compression):
    """Single bytes changed inside the strips. Not for LZMA: Python's module drops the pixels it decoded in
    the call that met the damage, where libtiff may already have all it needs."""
    im = RI.open(os.path.join(IMAGES, "hopper.ppm")).convert("1" if "g" in compression or "cc" in compression else "RGB")
    b = io.BytesIO()
    im.save(b, "TIFF", compression=compression, strip_size=4000)
    data = b.getvalue()
    for at in range(8, len(data) - 300, len(data) // 60):
        hurt = data[:at] + bytes([data[at] ^ 0x55]) + data[at + 1:]
        want, got = outcome(RI, hurt, 0), outcome(OI, hurt, 0)
        assert got == want, at


def stretched(data, more_offsets, more_counts):
    """The same file with entries added to (or cut from) the lists of strip offsets and sizes."""
    d = bytearray(data)
    at, = struct.unpack_from("<I", d, 4)
    for spot in range(at + 2, at + 2 + 12 * struct.unpack_from("<H", d, at)[0], 12):
        tag, kind, n, value = struct.unpack_from("<HHII", d, spot)
        if tag not in (273, 279):
            continue
        code = "H" if kind == 3 else "I"
        whole = n * struct.calcsize(code)
        nums = struct.unpack_from(f"<{n}{code}", d, spot + 8 if whole <= 4 else value)
        left = max(n + (more_offsets if tag == 273 else more_counts), 1)
        raw = struct.pack(f"<{left}I", *(nums + (7,) * left)[:left])
        struct.pack_into("<HI", d, spot + 2, 4, left)
        if left == 1:
            d[spot + 8:spot + 12] = raw
        else:
            d += bytes(len(d) & 1)
            struct.pack_into("<I", d, spot + 8, len(d))
            d += raw
    return bytes(d)


@pytest.mark.parametrize("rows", [1, 2, 4, 8])
@pytest.mark.parametrize("compression", ["tiff_lzw", "tiff_adobe_deflate", "packbits"])
def test_strip_lists_of_the_wrong_length(compression, rows):
    b = io.BytesIO()
    RI.linear_gradient("L").resize((40, 8)).save(b, "TIFF", compression=compression, tiffinfo={278: rows})
    for more in ((0, 0), (1, 0), (0, 1), (2, 0), (0, 2), (10, 0), (0, 10), (5, 5), (5, 6), (-1, 0), (0, -1), (-1, -1)):
        hurt = stretched(b.getvalue(), *more)
        assert outcome(OI, hurt, 0) == outcome(RI, hurt, 0), more


@pytest.mark.filterwarnings("ignore")
@pytest.mark.parametrize("mode", ["L", "RGB", "YCbCr", "CMYK"])
def test_damaged_jpeg_strips(mode):
    """Damage in the tables, in the rows and after the last row all end differently in libtiff. No 0xFF: it can
    make a marker, and tables found after one strip then change the next strip in libtiff but not here."""
    b = io.BytesIO()
    RI.open(os.path.join(IMAGES, "hopper.ppm")).convert(mode).save(b, "TIFF", compression="jpeg", tiffinfo={278: 64})
    data = b.getvalue()
    with RI.open(io.BytesIO(data)) as im:
        at, n = im.tag_v2[273][0], im.tag_v2[279][0]
    spots = [*range(at, at + 40), *range(at + 40, at + n - 8, 37), *range(at + n - 8, at + n)]
    for spot in spots:
        for value in (0x00, 0x79, 0xD9):
            hurt = data[:spot] + bytes([value]) + data[spot + 1:]
            assert outcome(OI, hurt, 0) == outcome(RI, hurt, 0), (spot - at, value)


@pytest.mark.filterwarnings("ignore")
@pytest.mark.parametrize("kind", [1, 3, 4, 6])
def test_jpeg_subsampling_tag(kind):
    """A readable tag must say what the JPEG inside says. Any other tag counts as missing."""
    b = io.BytesIO()
    RI.open(os.path.join(IMAGES, "hopper.ppm")).convert("YCbCr").save(b, "TIFF", compression="jpeg", tiffinfo={530: (1, 1)})
    data = bytearray(b.getvalue())
    at = data.find(struct.pack("<HHI", 530, 3, 2))
    assert at > 0
    for count in (0, 1, 2, 3):
        for h in (0, 1, 2, 3, 4, 66):
            for v in (0, 1, 2, 4):
                value = struct.pack("<HH", h, v) if kind in (3, 4) else bytes([h, v, 0, 0])
                struct.pack_into("<HHI4s", data, at, 530, kind, count, value)
                hurt = bytes(data)
                assert outcome(OI, hurt, 0) == outcome(RI, hurt, 0), (count, h, v)


TAGS = {
    292: 5, 266: 2, 270: "hello", 305: "odd", 33432: "c", 37000: 7, 65000: "abcd", 65001: (1, 2, 3), 65002: 1.7, 65003: b"xyz",
    65004: (1.5, 2.5), 65005: -1.3, 65006: 0.1,
}
OPTIONS = [{}, {"dpi": (72.5, 200)}, {"tiffinfo": {317: 2}}, {"strip_size": 1000}, {"tiffinfo": TAGS}]
CODECS = [
    None, "raw", "tiff_lzw", "packbits", "group3", "group4", "tiff_ccitt", "tiff_raw_16", "lzma", "zstd", "tiff_adobe_deflate",
    "webp", "tiff_thunderscan", "jpeg", "tiff_jpeg",
]
JPEG_OPTIONS = [
    {"quality": 3}, {"quality": 93}, {"tiffinfo": {284: 2}}, {"tiffinfo": {278: 8}}, {"tiffinfo": {278: 12}},
    {"tiffinfo": {530: (2, 2)}}, {"tiffinfo": {347: b"abcdefghijkl"}},
]


@pytest.mark.parametrize("compression", CODECS)
@pytest.mark.parametrize("mode", ["1", "L", "LA", "P", "RGB", "RGBA", "RGBX", "CMYK", "YCbCr", "I", "F", "I;16", "I;16B"])
def test_encode(mode, compression, monkeypatch):
    for module in (RT, OT):
        monkeypatch.setattr(module, "WRITE_LIBTIFF", True)
    base = RI.open(os.path.join(IMAGES, "hopper.ppm"))
    for size in ((128, 128), (37, 300), (1, 1), (9, 3)):
        real = base.resize(size).convert(mode) if mode != "I;16B" else base.resize(size).convert("I;16").convert("I").convert("I;16B")
        ours = OI.frombytes(mode, size, real.tobytes())
        if mode == "P":
            ours.putpalette(real.getpalette())
        for options in OPTIONS + JPEG_OPTIONS * (compression == "jpeg"):
            files = []
            for im in (real, ours):
                b = io.BytesIO()
                try:
                    im.save(b, "TIFF", compression=compression, **options)
                    files.append(b.getvalue())
                except OSError as e:
                    files.append(str(e))
            want, got = files
            if want != got and compression == "tiff_adobe_deflate":  # the engine's deflate is its own
                want, got = (outcome(RI, f, 0) for f in files)
            assert want == got, (size, options)


def test_zstd_without_pythons_own(monkeypatch):
    """What Pythons before 3.14 do: write with the engine, and have the real libtiff read it. Pillow's libtiff for
    Windows has no Zstandard, so there only our own reader looks at the files."""
    from turboimg._core import zstd

    monkeypatch.setattr(zstd, "_own", None)
    for size, mode in (((1, 1), "L"), ((200, 150), "RGB"), ((900, 700), "RGB"), ((301, 200), "I;16")):
        rng = random.Random(size[0])
        n = size[0] * size[1] * {"L": 1, "RGB": 3, "I;16": 2}[mode]
        data = bytes(rng.randrange(256) if i % 97 < 20 else i // 50 % 256 for i in range(n))
        out = io.BytesIO()
        OI.frombytes(mode, size, data).save(out, "TIFF", compression="zstd")
        assert OI.open(io.BytesIO(out.getvalue())).tobytes() == data
        if sys.platform == "win32":
            continue
        assert RI.open(io.BytesIO(out.getvalue())).tobytes() == data
        theirs = io.BytesIO()
        RI.frombytes(mode, size, data).save(theirs, "TIFF", compression="zstd")
        assert OI.open(io.BytesIO(theirs.getvalue())).tobytes() == data
    damaged = bytearray(out.getvalue())
    for i in range(8, len(damaged), 997):
        damaged[i] ^= 0x55
    try:
        OI.open(io.BytesIO(bytes(damaged))).load()
    except (OSError, SyntaxError):
        pass


@pytest.mark.parametrize("tag", [258, 259, 277, 278, 280, 281, 339, 32996])
def test_odd_entries(tag):
    """An entry changed or added, with every sort of type, count and value."""
    b = io.BytesIO()
    RI.linear_gradient("L").resize((40, 8)).save(b, "TIFF", compression="tiff_lzw", tiffinfo={339: 1})
    data = b.getvalue()
    at, = struct.unpack_from("<I", data, 4)
    n, = struct.unpack_from("<H", data, at)
    rows = [struct.unpack_from("<HHI4s", data, at + 2 + 12 * i) for i in range(n)]
    for kind in (0, 1, 3, 4, 5, 77):
        for count in (0, 1, 2, 3, 1 << 20):
            for value in (0, 1, 5, 8, 70000):
                mine = (tag, kind, count, struct.pack("<I", value))
                new = sorted([r for r in rows if r[0] != tag] + [mine], key=lambda r: r[0])
                hurt = bytearray(data)
                struct.pack_into("<I", hurt, 4, len(data))
                hurt += struct.pack("<H", len(new)) + b"".join(struct.pack("<HHI4s", *r) for r in new) + bytes(4)
                assert outcome(OI, bytes(hurt), 0) == outcome(RI, bytes(hurt), 0), (kind, count, value)
