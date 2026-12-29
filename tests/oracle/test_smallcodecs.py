"""The small codecs against Pillow: status, error code and pixels after every call, on made-up data that
is right, damaged or cut short, and the bytes of every encoder."""
import glob
import io
import os
import random

import PIL._imaging as real
import PIL.Image as RI
import pytest
import turboimg._imaging as ours
import turboimg.Image as OI

IMAGES = os.path.join(os.environ["PILLOW_SRC"], "Tests", "images")
INK = {"RGB": (9, 9, 9), "RGBA": (9, 9, 9, 9), "F": 1.5, "LA": (9, 9)}


def pixels(core, im):
    e = core.raw_encoder(im.mode, im.mode, 0, 1)
    e.setimage(im, (0, 0, *im.size))
    out = b""
    while True:
        _, err, s = e.encode(1 << 20)
        out += s
        if err:
            return out


def run(core, name, args, mode, size, data, chunk, extents=None):
    """Feeds data the way ImageFile.load does."""
    im = core.fill(mode, size, INK.get(mode, 9))
    d = getattr(core, name)(*args)
    d.setimage(im, extents)
    log, b, at = [], b"", 0
    while at < len(data):
        b += data[at:at + chunk]
        at += chunk
        n, err = d.decode(b)
        log.append((n, err))
        if n < 0:
            break
        b = b[n:]
    return log, pixels(core, im)


def same(name, args, mode, size, data, extents=None, chunks=(1 << 30, 700, 37)):
    for chunk in chunks:
        want = run(real, name, args, mode, size, data, chunk, extents)
        got = run(ours, name, args, mode, size, data, chunk, extents)
        assert want[0] == got[0], (name, args, size, chunk)
        assert want[1] == got[1], (name, args, size, chunk)


def noise(rng, n):
    """Bytes with runs, small counts and high bits, so run-length decoders see every kind of packet."""
    out = bytearray()
    while len(out) < n:
        k = rng.random()
        if k < 0.3:
            out += bytes([rng.randrange(256)]) * rng.randrange(1, 40)
        elif k < 0.6:
            out += rng.randbytes(rng.randrange(1, 9))
        elif k < 0.8:
            out += bytes(rng.choice((0x80, 0xC0, 0x7F, 0xFF, 0x81, 2, 0)) for _ in range(3))
        else:
            out += bytes(rng.randrange(8) for _ in range(6))
    return bytes(out[:n])


SIZES = [(1, 1), (7, 3), (16, 16), (33, 20), (200, 90)]
ROWS = [("1", "1"), ("L", "L"), ("P", "P;4"), ("P", "P;4L"), ("P", "P;2L"), ("RGB", "RGB"), ("RGB", "RGB;L"), ("RGB", "BGR;16"), ("RGBA", "BGRA")]


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("modes", ROWS)
@pytest.mark.parametrize("name", ["packbits_decoder", "sun_rle_decoder", "hex_decoder", "tga_rle_decoder", "pcx_decoder"])
def test_rows(name, modes, size):
    mode, raw = modes
    rng = random.Random(f"{name}{modes}{size}")
    bits = {"1": 1, "P;4": 4, "P;4L": 4, "P;2L": 2, "RGB": 24, "RGB;L": 24, "BGR;16": 16, "BGRA": 32}.get(raw, 8)
    row = (size[0] * bits + 7) // 8
    for n in (0, 5, 300, row * size[1] * 2 + 50):
        data = noise(rng, n)
        if name == "hex_decoder":
            data = data.hex(" ", 7).encode() + b"\nzz1"
        if name == "tga_rle_decoder":
            for ystep in (1, -1):
                same(name, (mode, raw, ystep, max(bits, 8)), mode, size, data)
        elif name == "pcx_decoder":
            for stride in (row, row + row % 2, row + 6, max(row - 1, 1)):
                if raw in ("P;4L", "P;2L"):
                    planes = int(raw[2])
                    stride = max(stride, planes * ((size[0] + 7) // 8))
                same(name, (mode, raw, stride), mode, size, data)
        else:
            same(name, (mode, raw), mode, size, data)


def test_rows_in_a_tile():
    data = noise(random.Random(4), 9000)
    for name, args in [("packbits_decoder", ("L", "L")), ("sun_rle_decoder", ("L", "L")), ("pcx_decoder", ("L", "L", 31)),
                       ("tga_rle_decoder", ("L", "L", -1, 8)), ("tga_rle_decoder", ("L", "L", 1, 8)), ("hex_decoder", ("L", "L"))]:
        same(name, args, "L", (50, 40), data.hex().encode() if name[0] == "h" else data, (7, 5, 38, 30))


@pytest.mark.parametrize("bpp", [1, 2, 3, 4])
def test_tga_well_formed(bpp):
    rng = random.Random(bpp)
    mode, raw = [("L", "L"), ("RGB", "BGR;15"), ("RGB", "BGR"), ("RGBA", "BGRA")][bpp - 1]
    w, h = 300, 40
    data = b""
    for _ in range(h):
        x = 0
        while x < w:
            n = min(rng.randrange(1, 129), w - x)
            x += n
            if rng.random() < 0.5:
                data += bytes([127 + n]) + rng.randbytes(bpp)
            else:
                data += bytes([n - 1]) + rng.randbytes(bpp * n)
    same("tga_rle_decoder", (mode, raw, -1, bpp * 8), mode, (w, h), data, chunks=(1 << 30, 65536, 1000))


def test_tga_with_one_bit_a_pixel():
    """Pillow counts bytes per pixel, so runs and literals are both empty here."""
    rng = random.Random(4)
    same("tga_rle_decoder", ("1", "1", 1, 1), "1", (200, 32), noise(rng, 900))
    same("tga_rle_decoder", ("1", "1", 1, 1), "1", (3000, 900), noise(rng, 9000))


@pytest.mark.parametrize("size", SIZES)
def test_xbm(size):
    rng = random.Random(1)
    n = (size[0] + 7) // 8 * size[1]
    good = b",".join(b"0x%02x" % rng.randrange(256) for _ in range(n)) + b"};"
    for data in (good, good.upper(), good.replace(b"0x", b"0X"), good[:-5], good.replace(b"a", b"zx")):
        same("xbm_decoder", (), "1", size, data)


def big_rows(kind, size, bands, what):
    """Rows to compress that are flat, noisy, or full of the bytes PCX uses as run heads."""
    rng = random.Random(f"{size}{what}")
    w, h = size
    out = bytearray()
    for y in range(h):
        if what == "white":
            out += b"\xff" * (w * bands)
        elif what == "noise":
            out += rng.randbytes(w * bands)
        elif what == "high":
            out += bytes(v | 0xC0 for v in rng.randbytes(w * bands))
        else:
            row = bytearray()
            while len(row) < w * bands:
                row += rng.randbytes(bands) * rng.randrange(1, 200) if rng.random() < 0.5 else rng.randbytes(bands * rng.randrange(1, 30))
            out += row[:w * bands]
    return bytes(out)


@pytest.mark.parametrize("what", ["white", "noise", "high", "mixed"])
@pytest.mark.parametrize("name", ["tga", "pcx", "xbm"])
def test_big_files(name, what):
    """Pictures large enough to decode in bands: in order, cut short, and with a byte changed."""
    rng = random.Random(name + what)
    # The odd width makes PCX pad its planes.
    mode, size, bands = {"tga": ("RGB", (701, 600), 3), "pcx": ("RGB", (701, 600), 3), "xbm": ("1", (3001, 700), 1)}[name]
    im = RI.frombytes("RGB", size, big_rows(name, size, 3, what)).convert(mode)
    f = io.BytesIO()
    im.save(f, name, **({"compression": "tga_rle"} if name == "tga" else {}))
    good = f.getvalue()
    head = {"tga": 18, "pcx": 128, "xbm": good.find(b"{") + 1}[name]
    files = [good, good[:-900], good[:len(good) // 2]]
    for _ in range(6):
        bad = bytearray(good)
        bad[rng.randrange(head, len(good))] = rng.choice((0, 0x78, 0x80, 0xC0, 0xC1, 0xFF, rng.randrange(256)))
        files.append(bytes(bad))
    body = [data[head:] for data in files]
    if name == "tga":
        for data in body:
            for up in (1, -1):
                same("tga_rle_decoder", (mode, "BGR", up, 24), mode, size, data, chunks=(1 << 30, 300_000))
    elif name == "pcx":
        for data in body:
            same("pcx_decoder", (mode, "RGB;L", 702 * 3), mode, size, data, chunks=(1 << 30, 300_000))
    else:
        for data in body:
            same("xbm_decoder", (), mode, size, data, chunks=(1 << 30, 300_000))
    for data in files:  # and through the plugins
        got = []
        for module in (RI, OI):
            try:
                opened = module.open(io.BytesIO(data))
                got.append(opened.convert("RGB").tobytes())
            except Exception as e:
                got.append((type(e).__name__, str(e)))
        assert got[0] == got[1]


@pytest.mark.parametrize("fill", [0, 1, 2, 3])
@pytest.mark.parametrize("bits", [0, 1, 3, 8, 12, 16, 24, 31, 32])
def test_bit(bits, fill):
    data = noise(random.Random(bits), 700)
    for sign in (0, 1):
        for pad in (0, 8):
            for ystep in (1, -1):
                same("bit_decoder", ("F", bits, pad, fill, sign, ystep), "F", (13, 9), data)


@pytest.mark.parametrize("size", [(2, 2), (24, 16), (32, 15), (96, 64)])
def test_pcd(size):
    w, h = size
    data = random.Random(2).randbytes(w * h * 3 // 2 + 40)
    same("pcd_decoder", (), "RGB", size, data)
    same("pcd_decoder", (), "RGB", size, data[:len(data) // 2])


def fli_frame(chunks, magic=0xF1FA):
    body = b"".join((len(d) + 6).to_bytes(4, "little") + k.to_bytes(2, "little") + d for k, d in chunks)
    return (len(body) + 16).to_bytes(4, "little") + magic.to_bytes(2, "little") + len(chunks).to_bytes(2, "little") + bytes(8) + body


def test_fli():
    rng = random.Random(6)
    size = (40, 20)
    le = lambda v: v.to_bytes(2, "little")
    for _ in range(1500):
        chunks = []
        for _ in range(rng.randrange(4)):
            kind = rng.choice((4, 7, 7, 11, 12, 12, 13, 15, 15, 16, 18, 5))
            if kind == 7:
                d = le(rng.randrange(1, 9))
                for _ in range(rng.randrange(1, 9)):
                    if rng.random() < 0.3:
                        d += le(65536 - rng.randrange(1, 4))
                    if rng.random() < 0.2:
                        d += le(0x8000 | rng.randrange(256))
                    k = rng.randrange(3)
                    d += le(k)
                    for _ in range(k):
                        n = rng.randrange(1, 6)
                        d += bytes([rng.randrange(6)]) + (bytes([256 - n]) + rng.randbytes(2) if rng.random() < 0.5 else bytes([n]) + rng.randbytes(n * 2))
            elif kind == 12:
                n = rng.randrange(1, 12)
                d = le(rng.randrange(12)) + le(n)
                for _ in range(n):
                    k = rng.randrange(3)
                    d += bytes([k])
                    for _ in range(k):
                        c = rng.randrange(1, 12)
                        d += bytes([rng.randrange(8)]) + (bytes([256 - c]) + rng.randbytes(1) if rng.random() < 0.5 else bytes([c]) + rng.randbytes(c))
            elif kind == 15:
                d = b""
                for _ in range(size[1]):
                    d += b"\1"
                    x = 0
                    while x < size[0]:
                        c = min(rng.randrange(1, 50), size[0] - x)
                        x += c
                        d += bytes([256 - c]) + rng.randbytes(c) if rng.random() < 0.5 else bytes([c]) + rng.randbytes(1)
            elif kind == 16:
                d = rng.randbytes(size[0] * size[1])
            else:
                d = rng.randbytes(rng.randrange(8))
            if rng.random() < 0.15:
                d = d[:rng.randrange(len(d) + 1)]
            chunks.append((kind, d + b"\0\0\0\0"))
        data = bytearray(fli_frame(chunks, 0xF1FA if rng.random() < 0.97 else 0xF100))
        if rng.random() < 0.2 and len(data) > 24:
            data[rng.randrange(16, len(data))] = rng.randrange(256)
        same("fli_decoder", (), "P", size, bytes(data), chunks=(1 << 30,))
    same("fli_decoder", (), "P", size, bytes(data)[:20])


def sgi_file(rng, w, h, bands, bpc, damage):
    rows, starts, lengths = b"", [], []
    at = 512 + 8 * bands * h
    for _ in range(bands * h):
        x, body, n = 0, b"", 0
        while x < w:
            c = min(rng.randrange(1, 128), w - x)
            x += c
            n += 1
            head = bytes(bpc - 1)
            body += head + bytes([128 | c]) + rng.randbytes(c * bpc) if rng.random() < 0.5 else head + bytes([c]) + rng.randbytes(bpc)
        if rng.random() < damage:
            body = body[:rng.randrange(len(body))]
        body += bytes(bpc)
        starts.append(at)
        lengths.append(n + 1 if rng.random() >= damage else rng.randrange(n + 2))
        rows += body
        at += len(body)
    table = b"".join(v.to_bytes(4, "big") for v in starts + lengths)
    return bytes(512) + table + rows


@pytest.mark.parametrize("bpc", [1, 2])
@pytest.mark.parametrize("bands", [1, 3, 4])
def test_sgi(bands, bpc):
    mode = {1: "L", 3: "RGB", 4: "RGBA"}[bands]
    raw = mode if bpc == 1 else mode + ";16B"
    rng = random.Random(bands * bpc)
    for w, h, damage in [(1, 1, 0), (300, 50, 0), (40, 300, 0), (30, 20, 0.02), (30, 20, 0.1), (300, 9, 0.1)] * 4:
        data = sgi_file(rng, w, h, bands, bpc, damage)
        for cut in (len(data), len(data) - 2, 512 + 4 * bands * h, 100):
            for ystep in (1, -1):
                got = []
                for core in (real, ours):
                    im = core.fill(mode, (w, h), INK.get(mode, 9))
                    d = core.sgi_rle_decoder(mode, raw, ystep, bpc)
                    d.setimage(im, (0, 0, w, h))
                    d.setfd(io.BytesIO(data[:cut]))
                    assert d.pulls_fd
                    got.append((d.decode(b""), pixels(core, im)))
                assert got[0] == got[1], (w, h, damage, cut, ystep)


BCN = [("RGBA", 1, ""), ("RGBA", 2, ""), ("RGBA", 3, ""), ("L", 4, ""), ("RGB", 5, ""), ("RGB", 5, "BC5S"),
       ("RGB", 6, ""), ("RGB", 6, "BC6HS"), ("RGBA", 7, "")]


@pytest.mark.parametrize("args", BCN)
def test_bcn_decode(args):
    rng = random.Random(str(args))
    mode, n, _ = args
    size = 8 if n in (1, 4) else 16
    for w, h in [(4, 4), (8, 12), (5, 3), (30, 17), (256, 256), (257, 101)]:
        blocks = (w + 3) // 4 * ((h + 3) // 4)
        data = b""
        for k in range(blocks):
            b = bytearray(rng.randbytes(size))
            if n == 7:
                b[0] = 1 << (k % 9) & 255 | (b[0] << (k % 9 + 1) & 255)
            if n == 6:
                b[0] = b[0] & 0xE0 | k % 32
            data += b
        same("bcn_decoder", args, mode, (w, h), data)
        same("bcn_decoder", args, mode, (w, h), data[:len(data) // 2 + 3])


def picture(mode, size, seed):
    rng = random.Random(seed)
    w, h = size
    n = len(mode) if mode in ("LA", "RGB", "RGBA", "CMYK") else 1
    out = bytearray()
    for y in range(h):
        for x in range(w):
            for c in range(n):
                v = (x * 3 + y * 5 * (c + 1)) & 255
                if rng.random() < 0.2:
                    v = rng.randrange(256)
                if (x // 9 + y // 5) % 3 == 0:
                    v = 40 * c
                if c == n - 1 and mode in ("LA", "RGBA"):
                    v = rng.choice((0, 255, v)) if (x // 6) % 2 else 255
                out.append(v)
    if mode == "1":
        return RI.frombytes("L", size, bytes(out)).convert("1").tobytes()
    return bytes(out)


def encode(core, module, name, args, mode, size, data, bufsize):
    im = module.frombytes(mode, size, data)
    im.load()
    e = getattr(core, name)(*args)
    e.setimage(im.im, (0, 0, *size))
    out = b""
    for _ in range(10**6):
        n, err, s = e.encode(bufsize)
        assert n == len(s)
        out += s
        if err:
            return err, out


ENCODERS = (
    [("tga_rle_encoder", m, (m, r, s)) for s in (1, -1) for m, r in [("L", "L"), ("LA", "LA"), ("RGB", "BGR"), ("RGBA", "BGRA")]]
    + [("pcx_encoder", m, (m, r, b)) for m, r, b in [("1", "1", 1), ("L", "L", 8), ("P", "P", 8), ("RGB", "RGB;L", 24)]]
    + [("xbm_encoder", "1", ("1", "1;R"))]
    + [("eps_encoder", m, (m, r)) for m, r in [("L", "L"), ("RGB", "RGB"), ("CMYK", "CMYK"), ("LA", "LA")]]
    + [("bcn_encoder", m, (m, n)) for n in (1, 2, 3, 5) for m in ("L", "LA", "RGB", "RGBA") if not (n == 5 and m in ("L", "LA"))]
)


@pytest.mark.parametrize("name,mode,args", ENCODERS)
@pytest.mark.parametrize("size", [(1, 1), (2, 2), (5, 7), (3, 40), (16, 16), (39, 26), (128, 9), (321, 130)])
def test_encoders(name, mode, args, size):
    data = picture(mode, size, 1)
    for bufsize in (1 << 22, 16384, 4000):
        want = encode(real, RI, name, args, mode, size, data, bufsize)
        got = encode(ours, OI, name, args, mode, size, data, bufsize)
        assert want == got


def short_runs(rng, n, bands):
    """Pixels in runs of every length that matters to a run-length encoder."""
    out = bytearray()
    while len(out) < n * bands:
        ink = bytes(rng.choice((0, 0x7F, 0xBF, 0xC0, 0xC1, 0xC2, 0xFF)) for _ in range(bands)) if rng.random() < 0.7 else rng.randbytes(bands)
        out += ink * rng.choice((1, 1, 1, 2, 2, 3, 4, 7, 8, 62, 63, 64, 65, 126, 127, 128, 129, 130, 257))
    return bytes(out[:n * bands])


SAVES = [("TGA", {"compression": "tga_rle"}, ("L", "P", "LA", "RGB", "RGBA")), ("PCX", {}, ("1", "L", "P", "RGB")), ("XBM", {}, ("1",)),
         ("TIFF", {"compression": "packbits"}, ("1", "L", "LA", "RGB", "RGBA", "CMYK", "I;16")), ("TIFF", {"compression": "tiff_lzw"}, ("1", "RGB")),
         ("TIFF", {}, ("RGB",)), ("EPS", {}, ("L", "RGB", "CMYK")), ("DDS", {"pixel_format": "DXT5"}, ("RGBA",))]


@pytest.mark.parametrize("size", [(1, 3), (129, 5), (255, 40), (256, 2), (1023, 700)])
@pytest.mark.parametrize("fmt,opts,modes", SAVES, ids=lambda v: str(v)[:24])
def test_saves(fmt, opts, modes, size, tmp_path):
    """Whole files, to memory and to disk, after something else in the file and over it."""
    rng = random.Random(f"{fmt}{size}")
    for mode in modes:
        bands = {"1": 1, "L": 1, "P": 1, "LA": 2, "I;16": 2, "RGB": 3}.get(mode, 4)
        n = size[0] * size[1]
        for data in (short_runs(rng, n, bands), rng.randbytes(n * bands)):
            files = []
            for module in (RI, OI):
                im = module.frombytes("L", size, data).convert("1") if mode == "1" else module.frombytes(mode, size, data)
                if mode == "P":
                    im.putpalette(bytes(range(256)) * 3)
                f = io.BytesIO()
                im.save(f, fmt, **opts)
                im.save(tmp_path / "x", fmt, **opts)
                disk = (tmp_path / "x").read_bytes()
                both = io.BytesIO(b"before" * 3)
                both.seek(0, 2)
                over = io.BytesIO(bytes(400))
                if fmt not in ("TIFF", "PCX"):  # these count from the start of the file
                    im.save(both, fmt, **opts)
                    both.write(b"after")
                if fmt != "TIFF":
                    im.save(over, fmt, **opts)
                files.append((f.getvalue(), f.tell(), disk, both.getvalue(), over.getvalue(), over.tell()))
            assert files[0] == files[1], (mode, [len(x) for x in files[0][:3] + files[1][:3] if type(x) is bytes])


def test_a_buffer_in_use():
    """While somebody looks at a BytesIO nothing can be written to it, and what it holds stays."""
    for module in (RI, OI):
        f = io.BytesIO(bytes(18))
        im = module.new("RGB", (900, 900), (1, 2, 3))
        view = f.getbuffer()
        with pytest.raises(BufferError):
            im.save(f, "TGA", compression="tga_rle")
        assert bytes(view) == bytes(18)


def test_xbm_small_buffer():
    e = ours.xbm_encoder("1", "1;R")
    r = real.xbm_encoder("1", "1;R")
    for x, m in ((e, OI), (r, RI)):
        x.setimage(m.new("1", (4000, 2)).im, (0, 0, 4000, 2))
    assert e.encode(100) == r.encode(100)


def test_errors():
    for name, args in [("bit_decoder", ("L",)), ("bcn_decoder", ("RGB", 1)), ("bcn_decoder", ("RGBA", 9)), ("hex_decoder", ("L", "nope")),
                       ("packbits_decoder", ("RGB", "1")), ("pcx_encoder", ("L", "BGR")), ("tga_rle_encoder", ("RGB", "P"))]:
        messages = []
        for core in (real, ours):
            with pytest.raises(ValueError) as e:
                getattr(core, name)(*args)
            messages.append(str(e.value))
        assert messages[0] == messages[1]
    for status in range(-12, 3):
        assert real.getcodecstatus(status) == ours.getcodecstatus(status)


EXTENSIONS = "pcx sgi rgb bw ras sun tga xbm fli flc pcd dds blp ftc ftu dcx im eps msp".split()
FILES = sorted(f for e in EXTENSIONS for f in glob.glob(os.path.join(IMAGES, "**", f"*.{e}"), recursive=True))


@pytest.mark.parametrize("path", FILES, ids=lambda p: os.path.relpath(p, IMAGES))
def test_fixture(path):
    got = []
    for module in (RI, OI):
        try:
            with module.open(path) as im:
                frames = []
                for i in range(min(getattr(im, "n_frames", 1), 12)):
                    im.seek(i)
                    im.load()
                    frames.append((im.mode, im.size, im.tobytes()))
                got.append(frames)
        except Exception as e:  # noqa: BLE001
            got.append((type(e).__name__, str(e).replace("turboimg", "PIL")))
    assert got[0] == got[1]
