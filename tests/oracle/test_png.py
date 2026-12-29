"""PNG reading and writing against the installed Pillow.

Only the PNG codec is under test, so images cross over as raw memory (`ours`, `packed`) rather than
through conversions that belong to other parts of the engine.
"""
from __future__ import annotations

import glob
import io
import os
import random
import struct
import sys
import warnings
import zlib

import numpy as np
import PIL.Image as RealImage
import PIL.ImageFile as RealFile
import PIL.PngImagePlugin as RealPng
import pytest
import turboimg.Image as OurImage
import turboimg.ImageFile as OurFile
import turboimg.ImagePalette as OurPalette
import turboimg.PngImagePlugin as OurPng
import turboimg._core.raw as OurRaw
from parity import raster

ROOTS = [os.environ.get("PILLOW_SRC", os.path.expanduser("~/ti/pillow-src")),
         os.environ.get("SHARP_SRC", os.path.expanduser("~/ti/sharp-src"))]
FILES = sorted(f for r in ROOTS for e in ("png", "apng") for f in glob.glob(f"{r}/**/*.{e}", recursive=True)
               if os.path.isfile(f))
WRITE_MODES = ("1", "L", "LA", "I;16", "P", "RGB", "RGBA")
SIZES = ((1, 1), (3, 2), (7, 5), (17, 9), (33, 31), (130, 67), (301, 199), (800, 600))


def ours(real):
    """A copy of a Pillow image as a turboimg image."""
    core = OurImage.core.new(real.mode, real.size)
    a = np.frombuffer(real.convert("L").tobytes() if real.mode == "1" else real.tobytes(), np.uint8)
    n = real.width * real.height
    if real.mode in ("LA", "PA", "La"):
        a = a.reshape(n, 2)[:, [0, 0, 0, 1]]
    elif real.mode == "RGB":
        a = np.concatenate([a.reshape(n, 3), np.full((n, 1), 255, np.uint8)], 1)
    a = np.ascontiguousarray(a)
    import ctypes

    ctypes.memmove(core.wptr(), a.ctypes.data, a.nbytes)
    im = OurImage.Image()
    im.im, im._mode, im._size = core, real.mode, real.size
    if real.mode == "P":
        im.palette = OurPalette.ImagePalette("RGB", real.palette.palette)
        core.putpalette("RGB", "RGB", bytes(real.palette.palette))
    return im


def packed(im, partial=False) -> bytes:
    """What Pillow's `tobytes` gives for the same image, from turboimg's memory. Rows that were never
    written have no alpha yet, so `partial` images are not checked for it."""
    if isinstance(im, RealImage.Image):
        return (im.convert("L") if im.mode == "1" else im).tobytes()
    im.load()
    a = np.frombuffer(im.im.view(), np.uint8)
    if im.mode in ("LA", "PA", "La"):
        a = a.reshape(-1, 4)
        assert (a[:, 0] == a[:, 1]).all() and (a[:, 0] == a[:, 2]).all()
        a = a[:, [0, 3]]
    elif im.mode == "RGB":
        a = a.reshape(-1, 4)
        assert partial or (a[:, 3] == 255).all()
        a = a[:, :3]
    return a.tobytes()


def outcome(png, image, data, truncated=False):
    """Everything a caller can see of opening and loading `data`."""
    file = OurFile if image is OurImage else RealFile
    file.LOAD_TRUNCATED_IMAGES = truncated
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            im = image.open(io.BytesIO(data) if isinstance(data, bytes) else data)
            assert im.format == "PNG"
            im.load()
            text = {k: str(v) for k, v in im.text.items()}
    except Exception as e:
        return type(e).__name__, str(e).split(" at 0x")[0]
    finally:
        file.LOAD_TRUNCATED_IMAGES = False
    palette = bytes(im.palette.palette) if im.mode == "P" else None
    return im.mode, im.size, packed(im, True), palette, repr(im.info), text, [c[:2] for c in im.private_chunks]


def agree(data, what=""):
    for truncated in (False, True):
        a = outcome(RealPng, RealImage, data, truncated)
        b = outcome(OurPng, OurImage, data, truncated)
        assert len(a) == len(b) and a[0:2] == b[0:2], (what, truncated, a[:2], b[:2])
        assert a == b, (what, truncated)


@pytest.mark.parametrize("path", FILES, ids=[os.path.relpath(f, next(r for r in ROOTS if f.startswith(r))) for f in FILES])
def test_reads_every_file(path):
    agree(path, path)
    with open(path, "rb") as f:
        agree(f.read(), path)


ANIMATED = [f for f in FILES if b"acTL" in open(f, "rb").read(4096)]


@pytest.mark.parametrize("path", ANIMATED, ids=[os.path.basename(f) for f in ANIMATED])
def test_reads_every_first_frame_in_order(path):
    """Frames before compositing, which is other people's code."""
    def frames(image):
        out = []
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            im = image.open(path)
            for i in range(getattr(im, "n_frames", 1)):
                try:
                    im._prev_im = None
                    im.seek(i)
                    im._prev_im = None
                    im.load()
                    out.append((im.tell(), im.mode, repr(im.info), packed(im)))
                except Exception as e:
                    out.append((type(e).__name__, str(e)))
                    break
        return out

    pytest.importorskip("turboimg")
    if not hasattr(OurImage.core.ImagingCore, "crop"):
        pytest.skip("needs crop and paste")
    assert frames(RealImage) == frames(OurImage)


# ---------------------------------------------------------------------- files made here

def chunk(cid: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + cid + data + struct.pack(">I", zlib.crc32(cid + data))


KINDS = [(1, 0, 1), (2, 0, 2), (4, 0, 4), (8, 0, 8), (16, 0, 16), (8, 2, 24), (16, 2, 48), (1, 3, 1), (2, 3, 2),
         (4, 3, 4), (8, 3, 8), (8, 4, 16), (16, 4, 32), (8, 6, 32), (16, 6, 64)]


def scanlines(rng, w, h, bits, interlaced, filters=5):
    """Random filtered scanlines, for all of Adam7's passes if asked."""
    shapes = [(w, h)]
    if interlaced:
        shapes = [((w - x + sx - 1) // sx, (h - y + sy - 1) // sy) for x, y, sx, sy in (
            (0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))]
    out = []
    for pw, ph in shapes:
        if pw > 0 and ph > 0:
            a = rng.integers(0, 256, (ph, 1 + (pw * bits + 7) // 8), np.uint8)
            if rng.integers(2):
                a &= 3
            a[:, 0] = rng.integers(0, filters, ph)
            out.append(a.tobytes())
    return b"".join(out)


def png(rng, w, h, depth, color, stream, cuts=(), interlaced=0, tail=b"") -> bytes:
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, color, 0, 0, interlaced))
    if color == 3:
        out += chunk(b"PLTE", rng.integers(0, 256, 768, np.uint8).tobytes())
    cuts = [0, *sorted(min(c, len(stream)) for c in cuts), len(stream)]
    for a, b in zip(cuts, cuts[1:]):
        out += chunk(b"IDAT", stream[a:b])
    return out + tail + chunk(b"tEXt", b"k\0v") + chunk(b"IEND", b"")


@pytest.mark.parametrize("interlaced", [0, 1])
@pytest.mark.parametrize("depth,color,bits", KINDS)
def test_reads_every_kind(depth, color, bits, interlaced):
    rng = np.random.default_rng([depth, color, interlaced])
    for w, h in (*SIZES, (1, 9), (5, 1), (2, 2), (700, 3), (8, 8), (9, 400)):
        data = zlib.compress(scanlines(rng, w, h, bits, interlaced), int(rng.integers(0, 10)))
        cuts = rng.integers(0, len(data) + 1, rng.integers(0, 6)).tolist()
        agree(png(rng, w, h, depth, color, data, cuts, interlaced), (w, h))


@pytest.mark.parametrize("seed", range(150))
def test_broken_files_fail_the_same(seed):
    rng, r = np.random.default_rng(seed), random.Random(seed)
    depth, color, bits = r.choice(KINDS)
    w, h = r.choice(((5, 4), (40, 30), (200, 150), (400, 300)))
    interlaced = r.random() < 0.3
    raw = scanlines(rng, w, h, bits, interlaced, r.choice((5, 5, 5, 6)))
    how = r.randrange(8)
    if how == 0:
        raw = raw[:r.randrange(len(raw))]
    elif how == 1:
        raw = raw[:(1 + (w * bits + 7) // 8) * r.randrange(1, h)]  # ends with a row
    elif how == 2:
        raw += bytes(r.randrange(1, 1000))
    data = zlib.compress(raw, r.choice((0, 1, 6)))
    if how == 3:
        data = data[:-4] + bytes(4)
    elif how == 4:
        data = data[:r.randrange(len(data))]
    elif how == 5:
        at = r.randrange(len(data))
        data = data[:at] + bytes([data[at] ^ (1 << r.randrange(8))]) + data[at + 1:]
    elif how == 6:
        data += bytes(r.randrange(1, 40))
    cuts = [r.randrange(len(data) + 1) for _ in range(r.randrange(5))]
    if r.random() < 0.5:
        cuts += [len(data) - k for k in range(r.randrange(6))]
    file = png(rng, w, h, depth, color, data, cuts, int(interlaced), chunk(b"IDAT", b"") if r.random() < 0.2 else b"")
    if how == 7:
        file = file[:r.randrange(60, len(file))]
    agree(file, how)


def big_file(writer: str, kind: str, level: int) -> bytes:
    """Large enough that several threads share its data."""
    rng = np.random.default_rng(4)
    w, h = 1600, 1200
    y, x = np.mgrid[0:h, 0:w]
    if kind in ("LA", "RGBA", "I;16"):  # a drawing, inflated on one thread while others unfilter
        a = rng.integers(0, 256, (60, 80, 4))[y // 40, x // 33]
        a[300:320, :, 1] = rng.integers(0, 256, (20, w))
        a[y % 97 == 0] = (1, 2, 3, 4)
        n = {"LA": 2, "RGBA": 4, "I;16": 2}[kind]
        size, a = (w, h * 4 // n), np.concatenate([a] * (4 // n))[:, :, :n].astype(np.uint8)
        image, out = OurImage if writer == "ours" else RealImage, io.BytesIO()
        image.frombytes(kind, size, a.tobytes()).save(out, "PNG", compress_level=level)
        return out.getvalue()
    if kind == "smooth":
        a = np.stack([x // 9 + y // 5, x // 4, (x * y) >> 13], 2) + rng.integers(0, 6, (h, w, 3))
    else:
        a = rng.integers(0, 256, (40, 40, 3))[(y // 7) % 40, (x // 3 + y // 50) % 40]
    image = OurImage if writer == "ours" else RealImage
    out = io.BytesIO()
    image.frombytes("RGB", (w, h), a.astype(np.uint8).tobytes()).save(out, "PNG", compress_level=level)
    return out.getvalue()


@pytest.mark.parametrize("level", [1, 6])
@pytest.mark.parametrize("kind", ["smooth", "tiles", "LA", "RGBA", "I;16"])
@pytest.mark.parametrize("writer", ["ours", "pillow"])
def test_large_files_and_broken_ones(writer, kind, level):
    data = big_file(writer, kind, level)
    agree(data)
    rng = np.random.default_rng(level)
    parts, at = [], 8
    while at < len(data):
        n = int.from_bytes(data[at:at + 4], "big")
        if data[at + 4:at + 8] == b"IDAT":
            parts.append(data[at + 8:at + 8 + n])
        at += n + 12
    stream = b"".join(parts)
    head = data[:data.index(b"IDAT") - 4]

    def wrap(s: bytes) -> bytes:
        return head + chunk(b"IDAT", s) + chunk(b"IEND", b"")

    agree(wrap(stream))
    agree(data[:len(data) * 2 // 3], "cut short")
    agree(wrap(stream[:len(stream) // 2]), "stream cut short")
    agree(wrap(stream[:-2]), "checksum cut")
    agree(wrap(stream[:-1] + bytes([stream[-1] ^ 1])), "checksum")
    for _ in range(12):  # one flipped bit, with a chunk checksum that says all is well
        k = int(rng.integers(2, len(stream) - 4))
        agree(wrap(stream[:k] + bytes([stream[k] ^ (1 << int(rng.integers(8)))]) + stream[k + 1:]), f"bit in byte {k}")


@pytest.mark.parametrize("seed", range(60))
def test_decoder_in_pieces(seed):
    """The bare decoder, fed as `ImageFile.load` might: same answers, same pixels."""
    rng, r = np.random.default_rng(seed), random.Random(seed)
    mode, rawmode, bits = r.choice((("RGB", "RGB", 24), ("RGBA", "RGBA", 32), ("L", "L", 8), ("L", "L;2", 2),
                                    ("I;16", "I;16B", 16), ("LA", "LA", 16), ("RGB", "RGB;16B", 48)))
    w, h, interlaced = r.randrange(1, 90), r.randrange(1, 70), r.randrange(2)
    data = zlib.compress(scanlines(rng, w, h, bits, interlaced, r.choice((5, 5, 6))), r.randrange(10))
    if r.random() < 0.4:
        at = r.randrange(len(data))
        data = data[:at] + bytes([data[at] ^ (1 << r.randrange(8))]) + data[at + 1:]
    box = (3, 2, 3 + w, 2 + h)
    pair = []
    for image in (RealImage, OurImage):
        core = image.core.new(mode, (w + 5, h + 4))
        d = image.core.zip_decoder(mode, rawmode, interlaced)
        d.setimage(core, box)
        pair.append((core, d))
    at = 0
    while at < len(data):
        n = r.choice((1, 7, 100, 5000))
        a, b = pair[0][1].decode(data[at:at + n]), pair[1][1].decode(data[at:at + n])
        assert a == b, at
        if a[0] < 0:
            break
        at += n
    for _, d in pair:
        d.cleanup()
    real, our = RealImage.Image(), OurImage.Image()
    for im, (core, _) in zip((real, our), pair):
        im.im, im._mode, im._size = core, mode, core.size
    assert packed(real) == packed(our, True)


# ---------------------------------------------------------------------- writing

def source(mode, size, seed):
    if mode == "I;16":
        rng = np.random.default_rng(seed)
        return RealImage.frombytes(mode, size, rng.integers(0, 65536, size[0] * size[1], np.uint16).tobytes())
    im = RealImage.frombytes(mode, size, raster(mode, size, seed))
    if mode == "P":
        im.putpalette(np.random.default_rng(seed).integers(0, 256, 768, np.uint8).tobytes())
    return im


@pytest.mark.parametrize("level", [*range(10), "optimize"])
@pytest.mark.parametrize("mode", WRITE_MODES)
def test_pillow_reads_what_we_write(mode, level):
    options = {"optimize": True} if level == "optimize" else {"compress_level": level}
    for seed, size in enumerate(SIZES):
        real = source(mode, size, seed)
        a, b = io.BytesIO(), io.BytesIO()
        real.save(a, "PNG", **options)
        ours(real).save(b, "PNG", **options)
        back, want = RealImage.open(b), RealImage.open(a)
        assert (back.mode, back.info) == (want.mode, want.info)
        assert packed(back) == packed(want), size
        # Noise can't shrink and flat areas shrink to nothing; either way ours may not be bigger by much.
        # Pillow's own files differ between systems (ours don't), and are up to 2% smaller on Windows.
        assert b.tell() <= a.tell() * (1.08 if sys.platform == "win32" else 1.05) + 64, (size, a.tell(), b.tell())
        agree(b.getvalue(), size)


@pytest.mark.parametrize("strategy", range(5))
@pytest.mark.parametrize("dictionary", [b"", b"abcabc" * 400])
def test_strategies_and_dictionary(strategy, dictionary):
    for mode in ("RGB", "L", "P"):
        real = source(mode, (301, 199), 2)
        a, b = io.BytesIO(), io.BytesIO()
        o = {"compress_type": strategy, "dictionary": dictionary}
        real.save(a, "PNG", **o)
        ours(real).save(b, "PNG", **o)
        if dictionary:
            streams = [b"".join(c[1] for c in chunks(x.getvalue()) if c[0] == b"IDAT") for x in (a, b)]
            raws = [zlib.decompressobj(zdict=dictionary).decompress(s) for s in streams]
            assert len(raws[0]) == len(raws[1])
        else:
            assert packed(RealImage.open(b)) == packed(real)


@pytest.mark.parametrize("seed", range(12))
def test_flat_areas_share_blocks(seed):
    """Flat stretches leave a part of the stream with few symbols; such parts are written together."""
    rng = np.random.default_rng(seed)
    w, h = int(rng.integers(300, 1500)), int(rng.integers(300, 900))
    px = np.zeros((h, w, 4), np.uint8)
    for _ in range(int(rng.integers(0, 12))):
        x, y = int(rng.integers(w)), int(rng.integers(h))
        px[y:y + int(rng.integers(1, h)), x:x + int(rng.integers(1, w))] = rng.integers(0, 256, 4)
    if seed % 3:
        top = int(rng.integers(h))
        px[top:top + h // 4] = rng.integers(0, 256 if seed % 2 else 3, px[top:top + h // 4].shape)
    for level in (1, 4, 6, 9):
        out = io.BytesIO()
        OurImage.fromarray(px).save(out, "PNG", compress_level=level)
        assert np.array_equal(np.asarray(RealImage.open(out)), px), level


def chunks(data):
    at = 8
    while at < len(data):
        n = int.from_bytes(data[at:at + 4], "big")
        assert zlib.crc32(data[at + 4:at + 8 + n]) == int.from_bytes(data[at + 8 + n:at + 12 + n], "big")
        yield data[at + 4:at + 8], data[at + 8:at + 8 + n]
        at += 12 + n


@pytest.mark.parametrize("mode,bits", [("L", 1), ("L", 2), ("L", 4), ("P", 1), ("P", 2), ("P", 4)])
def test_few_bits(mode, bits):
    for size in SIZES:
        w, h = size
        a = np.random.default_rng(bits).integers(0, 1 << bits if mode == "P" else 256, (h, w), np.uint8)
        real = RealImage.frombytes(mode, size, a.tobytes())
        if mode == "P":
            real.putpalette(bytes(range(3 << bits)))
        x, y = io.BytesIO(), io.BytesIO()
        real.save(x, "PNG", bits=bits)
        ours(real).save(y, "PNG", bits=bits)
        assert packed(RealImage.open(x)) == packed(RealImage.open(y))


def test_files_and_streams(tmp_path):
    """A real file, a pipe-like object and a custom chunk writer take different paths."""
    real = source("RGB", (301, 199), 0)
    our = ours(real)
    our.save(tmp_path / "a.png")
    assert packed(RealImage.open(tmp_path / "a.png")) == packed(real)
    assert packed(OurImage.open(tmp_path / "a.png")) == packed(real)

    class Sink:
        data = b""

        def write(self, b):
            self.data += bytes(b)

    s = Sink()
    our.save(s, "PNG")
    assert packed(RealImage.open(io.BytesIO(s.data))) == packed(real)
    got = OurPng.getchunks(our)
    assert zlib.decompress(b"".join(c[1] for c in got if c[0] == b"IDAT"))
    assert [c[0] for c in got][:2] == [b"IHDR", b"IDAT"]

    class Source(io.RawIOBase):
        """Reads a little at a time, and has no file descriptor."""

        def __init__(self, b):
            self.b = io.BytesIO(b)

        def read(self, n=-1):
            return self.b.read(n)

        def seek(self, *a):
            return self.b.seek(*a)

        def tell(self):
            return self.b.tell()

    assert packed(OurImage.open(Source(s.data))) == packed(real)


@pytest.mark.parametrize("mode", ["L", "LA", "RGB", "RGBA"])
def test_box_of_differences(mode):
    from PIL import ImageChops

    r = random.Random(mode)
    for size in ((1, 1), (5, 3), (31, 40), (33, 2), (300, 200), (1200, 900)):
        a = source(mode, size, 0)
        for n in (0, 1, 1, 2, 5):
            b = a.copy()
            for _ in range(n):
                x, y, k = r.randrange(size[0]), r.randrange(size[1]), r.randrange(len(a.getbands()))
                v = a.getpixel((x, y))
                v = list(v) if isinstance(v, tuple) else [v]
                v[k] ^= 1 << r.randrange(8)
                b.putpixel((x, y), tuple(v) if len(v) > 1 else v[0])
            want = ImageChops.subtract_modulo(a.convert("RGBA"), b.convert("RGBA")).getbbox(alpha_only=False)
            assert OurImage.core.zip_differing(ours(a).im, ours(b).im) == want, (size, n)


@pytest.mark.parametrize("mode", ["L", "LA", "RGB", "RGBA", "P", "1", "I;16"])
@pytest.mark.parametrize("disposal,blend", [(0, 0), (1, 0), (2, 1), ([0, 1, 2, 0, 1], [1, 0, 1, 0, 0])])
def test_animations_are_written_alike(mode, disposal, blend):
    if mode in ("P", "1", "I;16") and not hasattr(OurImage.core.ImagingCore, "convert"):
        pytest.skip("needs convert")
    rng = np.random.default_rng(4)
    frames = [source(mode, (120, 90), 2)]
    for k in range(4):
        im = frames[-1].copy()
        if k != 2:  # one frame that changes nothing
            x, y = int(rng.integers(0, 100)), int(rng.integers(0, 70))
            im.paste(source(mode, (20, 15), k), (x, y))
        frames.append(im)
    files = []
    for change in (lambda im: im, ours):
        out = io.BytesIO()
        first, *rest = map(change, frames)
        try:
            first.save(out, "PNG", save_all=True, append_images=rest, duration=[10, 20, 30, 40, 50],
                       disposal=disposal, blend=blend)
        except ValueError as e:  # Pillow can't clear a frame that is not RGBA
            files.append(str(e))
        else:
            files.append(out.getvalue())
    if isinstance(files[0], str):
        assert files[0] == files[1]
        return
    controls = [[c for c in chunks(f) if c[0] in (b"acTL", b"IHDR", b"PLTE", b"tRNS")] for f in files]
    assert controls[0] == controls[1]
    # Pillow numbers each 64 KB chunk; ours are whole. Apart from that number the frame headers agree.
    headers = [[c[1][4:] for c in chunks(f) if c[0] == b"fcTL"] for f in files]
    assert headers[0] == headers[1]
    a, b = (RealImage.open(io.BytesIO(f)) for f in files)
    for i in range(getattr(a, "n_frames", 1)):
        a.seek(i)
        b.seek(i)
        assert packed(a) == packed(b), i


RAW_IN = [(m, r) for m, table in OurRaw.UNPACKERS.items() for r in table]
RAW_OUT = [(m, r) for m, table in OurRaw.PACKERS.items() for r in table]


def raster_of(core, im) -> bytes:
    e = core.raw_encoder(im.mode, {"1": "L"}.get(im.mode, im.mode))
    e.setimage(im, None)
    return e.encode(1 << 20)[2]


@pytest.mark.parametrize("interlaced", [0, 1])
@pytest.mark.parametrize("mode,rawmode", RAW_IN)
def test_reads_every_rawmode(mode, rawmode, interlaced):
    """PNG uses a few of these; `frombytes(.., "zip", rawmode)` takes them all."""
    rng = np.random.default_rng(1)
    bits = OurRaw.UNPACKERS[mode][rawmode][1]
    if interlaced and (rawmode in ("P;2L", "P;4L", "I;12") or (bits < 8 and rawmode.endswith("R"))):
        pytest.skip("Pillow unpacks bits of neighbouring pixels, or memory outside of its buffer")
    for w, h in ((13, 9), (40, 31)):
        data = zlib.compress(scanlines(rng, w, h, bits, interlaced))
        results = []
        for core in (RealImage.core, OurImage.core):
            im = core.new(mode, (w, h))
            d = core.zip_decoder(mode, rawmode, interlaced)
            d.setimage(im, None)
            results.append((d.decode(data), raster_of(core, im)))
        assert results[0] == results[1]


@pytest.mark.parametrize("seed", range(40))
def test_every_call_answers_alike(seed):
    """Drawings, whose matches span many rows: what Pillow does then depends on when zlib reads the last byte."""
    r = random.Random(seed)
    for _ in range(200):
        w, h, interlaced = r.randrange(1, 30), r.randrange(1, 30), int(r.random() < 0.3)
        raw = bytearray(scanlines(np.random.default_rng(r.randrange(9**9)), w, h, 24, interlaced, r.choice((1, 5))))
        n = r.choice((1, 3, 3 * w + 1, 50))
        for i in range(n, len(raw)):
            if r.random() < 0.995:
                raw[i] = raw[i - n] if r.random() < 0.999 else raw[i]
        data = bytearray(zlib.compress(raw[:r.choice((len(raw), len(raw) // 2))], r.choice((0, 1, 6, 9))))
        if r.random() < 0.7:
            data[r.randrange(2, len(data))] ^= 1 << r.randrange(8)
        if r.random() < 0.5:
            del data[r.randrange(2, len(data)):]
        cuts = [0, *sorted(r.randrange(len(data) + 1) for _ in range(r.randrange(5))), len(data)]
        results = []
        for core in (RealImage.core, OurImage.core):
            im = core.new("RGB", (w, h))
            d = core.zip_decoder("RGB", "RGB", interlaced)
            d.setimage(im, None)
            calls = []
            for a, b in zip(cuts, cuts[1:]):
                calls.append(d.decode(bytes(data[a:b])))
                if calls[-1][0] < 0:
                    break
            d.cleanup()
            results.append((calls, raster_of(core, im)))
        assert results[0] == results[1], (w, h, interlaced, cuts, data.hex())


@pytest.mark.parametrize("mode,rawmode", RAW_OUT)
def test_writes_every_rawmode(mode, rawmode):
    w, h = 40, 31
    data = np.random.default_rng(1).integers(0, 256, w * h * 4, np.uint8).tobytes()
    streams = []
    for image in (RealImage, OurImage):
        core = image.core.new(mode, (w, h))
        op = {"1": "1;8"}.get(mode, mode)
        d = image.core.raw_decoder(mode, op, 0, 1)
        d.setimage(core, None)
        d.decode(data)
        e = image.core.zip_encoder(mode, rawmode)
        e.setimage(core, None)
        code = e.encode(1 << 20)
        assert code[1] == 1
        streams.append(zlib.decompress(code[2]))
    bpp = max(1, len(streams[0]) // h // w)
    assert unfiltered(streams[0], h, bpp) == unfiltered(streams[1], h, bpp)


def unfiltered(raw: bytes, h: int, bpp: int) -> list[bytes]:
    n = len(raw) // h
    rows, up = [], bytes(n - 1)
    for y in range(h):
        kind, row = raw[y * n], bytearray(raw[y * n + 1:(y + 1) * n])
        for i in range(n - 1):
            a, b, c = (row[i - bpp], up[i], up[i - bpp]) if i >= bpp else (0, up[i], 0)
            p = a + b - c
            near = min((abs(p - a), 0, a), (abs(p - b), 1, b), (abs(p - c), 2, c))[2]
            row[i] = (row[i] + (0, a, b, (a + b) // 2, near)[kind]) & 255
        rows.append(bytes(row))
        up = row
    return rows


def test_arguments():
    im, r = OurImage.core.new("L", (4, 4)), RealImage.core.new("L", (4, 4))
    for mode, rawmode in (("L", "RGB"), ("RGB", "L"), ("nope", "L")):
        for make in ("zip_decoder", "zip_encoder"):
            for core in (OurImage.core, RealImage.core):
                with pytest.raises(ValueError):
                    getattr(core, make)(mode, rawmode)
    for make in ("zip_decoder", "zip_encoder"):
        for extents in ((0, 0, 5, 4), (-1, 0, 4, 4), (2, 0, 2, 4), (1, 2, 3), "abcd", (0, 0, 1.5, 2)):
            errors = []
            for core, target in ((OurImage.core, im), (RealImage.core, r)):
                with pytest.raises((ValueError, SystemError)) as e:
                    getattr(core, make)("L", "L").setimage(target, extents)
                errors.append((e.type, str(e.value)))
            assert errors[0] == errors[1]
    e, d = OurImage.core.zip_encoder("L", "L", 0, 17), RealImage.core.zip_encoder("L", "L", 0, 17)
    e.setimage(im, None)
    d.setimage(r, None)
    assert e.encode(100) == d.encode(100)
