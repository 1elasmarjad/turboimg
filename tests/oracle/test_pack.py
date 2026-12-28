"""Raw modes: every unpacker and packer, strides, tiles, bottom-up files and split input."""
from __future__ import annotations

import numpy as np
import PIL.Image as RealImage
import pytest
import turboimg.Image as OurImage
from parity import both, MODES, raster, same, SIZES, words
from turboimg._core import raw

real, ours = RealImage.core, OurImage.core
UNPACK = [(m, r) for m, t in raw.UNPACKERS.items() for r in t]
PACK = [(m, r) for m, t in raw.PACKERS.items() for r in t]
ALL_MODES = list(raw.UNPACKERS)
WIDTHS = (1, 2, 3, 5, 8, 9, 15, 16, 17, 31, 33, 40, 65, 130, 257)


def rgbx(core) -> bytes:
    """Every stored byte, padding included."""
    table = {"RGB": "RGBX", "YCbCr": "YCbCrX"}
    e = getattr(real if type(core).__module__ != ours.ImagingCore.__module__ else ours, "raw_encoder")(
        core.mode, table.get(core.mode, core.mode))
    e.setimage(core, None)
    return e.encode(core.size[0] * core.size[1] * 4 + 64)[2]


def filled(mode, size, seed=5):
    """Two cores holding the same random pixels."""
    rng = np.random.default_rng(seed)
    out = []
    data = rng.integers(0, 256, (size[1], size[0] * 4), np.uint8).tobytes()
    for core in (real, ours):
        im = core.new(mode, size)
        d = core.raw_decoder(mode, {"RGB": "RGBX", "YCbCr": "YCbCrX", "1": "1;8"}.get(mode, mode))
        d.setimage(im, None)
        assert d.decode(data)[0] == -1
        out.append(im)
    return out


def test_same_table():
    """Pillow has exactly our pairs, tried over every name either side knows."""
    names = sorted({r for _, r in UNPACK + PACK} | {"RGBa;L", "I;24", "L;8", "P;8", "PA;4", "nope"})
    for mode in ALL_MODES:
        for name in names:
            for make in ("raw_decoder", "raw_encoder"):
                got = []
                for core in (real, ours):
                    try:
                        getattr(core, make)(mode, name)
                        got.append(None)
                    except ValueError as e:
                        got.append(words(e))
                assert got[0] == got[1], (make, mode, name)


@pytest.mark.parametrize("mode, rawmode", UNPACK)
def test_unpack(mode, rawmode):
    rng = np.random.default_rng(1)
    for w in WIDTHS:
        h = 3
        row = raw.row_bytes(rawmode, raw.UNPACKERS[mode][rawmode][1], w)
        data = rng.integers(0, 256, row * h, np.uint8)
        if ";64" in rawmode:
            data = rng.normal(0, 1e6, w * h).astype(">f8" if "B" in rawmode else "<f8").view(np.uint8)
        if "a" in rawmode:  # premultiplied: make opaque, clear and thin pixels common
            data[rng.random(data.size) < 0.4] = 255
            data[rng.random(data.size) < 0.2] = 0
        a, b = filled(mode, (w, h))
        for core, im in ((real, a), (ours, b)):
            d = core.raw_decoder(mode, rawmode)
            d.setimage(im, None)
            assert d.decode(data.tobytes()) == (-1, 0)
        assert rgbx(a) == rgbx(b), (mode, rawmode, w)


@pytest.mark.parametrize("mode, rawmode", PACK)
def test_pack(mode, rawmode):
    for w in WIDTHS:
        a, b = filled(mode, (w, 3), w)
        got = []
        for core, im in ((real, a), (ours, b)):
            e = core.raw_encoder(mode, rawmode)
            e.setimage(im, None)
            got.append(e.encode(100_000))
        assert got[0] == got[1], (mode, rawmode, w)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("size", SIZES)
def test_roundtrip(mode, size):
    for seed in range(2):
        a, b = both(mode, size, seed)
        same(a, b)
        assert b.tobytes() == a.tobytes()


@pytest.mark.parametrize("mode, rawmode", [("RGB", "BGR"), ("L", "L;4"), ("1", "1;I"), ("P", "P;4L"), ("RGBA", "RGBA"), ("I;16", "I;12")])
@pytest.mark.parametrize("ystep", (1, -1, 0))
def test_decode_in_pieces(mode, rawmode, ystep):
    rng = np.random.default_rng(3)
    for trial in range(30):
        w, h = int(rng.integers(1, 40)), int(rng.integers(1, 12))
        x0, y0 = int(rng.integers(0, w)), int(rng.integers(0, h))
        box = x0, y0, int(rng.integers(x0, w)) + 1, int(rng.integers(y0, h)) + 1
        need = raw.row_bytes(rawmode, raw.UNPACKERS[mode][rawmode][1], box[2] - box[0])
        stride = int(rng.choice([0, need, need + 1, need + 7, max(1, need - 1)]))
        data = rng.integers(0, 256, max(stride, need) * h + 20, np.uint8).tobytes()
        logs = []
        ims = filled(mode, (w, h))
        cuts = rng.integers(1, need * 3 + 2, 200).tolist()
        for core, im in zip((real, ours), ims):
            d = core.raw_decoder(mode, rawmode, stride, ystep)
            d.setimage(im, box)
            log, held, at = [], b"", 0
            for c in cuts:
                held += data[at : at + c]
                at += c
                n, err = d.decode(held)
                log.append((n, err))
                if n < 0:
                    break
                held = held[n:]
            logs.append(log)
        assert logs[0] == logs[1], (w, h, box, stride)
        assert rgbx(ims[0]) == rgbx(ims[1]), (w, h, box, stride)


@pytest.mark.parametrize("mode, rawmode", [("RGB", "RGB"), ("L", "L"), ("1", "1;R"), ("RGBA", "BGR"), ("P", "P;2")])
def test_encode_in_pieces(mode, rawmode, tmp_path):
    rng = np.random.default_rng(4)
    for trial in range(30):
        w, h = int(rng.integers(1, 40)), int(rng.integers(1, 12))
        x0, y0 = int(rng.integers(0, w)), int(rng.integers(0, h))
        box = x0, y0, int(rng.integers(x0, w)) + 1, int(rng.integers(y0, h)) + 1
        need = ((box[2] - box[0]) * raw.PACKERS[mode][rawmode][1] + 7) // 8
        stride = int(rng.choice([0, need, need + 5, max(1, need - 1)]))
        ystep = int(rng.choice([1, -1]))
        size = int(rng.integers(max(1, need - 1), need * 4 + 9))
        ims = filled(mode, (w, h), trial)
        logs, files = [], []
        for core, im in zip((real, ours), ims):
            e = core.raw_encoder(mode, rawmode, stride, ystep)
            e.setimage(im, box)
            log = []
            while True:
                log.append(e.encode(size))
                if log[-1][1]:
                    break
            logs.append(log)
            e = core.raw_encoder(mode, rawmode, stride, ystep)
            e.setimage(im, box)
            with open(tmp_path / "f", "wb") as f:
                code = e.encode_to_file(f.fileno(), 4096)
            files.append((code, (tmp_path / "f").read_bytes()))
        assert logs[0] == logs[1]
        assert files[0] == files[1]


def test_errors():
    for extents in (None, (0, 0, 4, 4), (0, 0, 5, 4), (-1, 0, 2, 2), (2, 2, 2, 3), [0, 0, 4, 4], (0, 0, 1), (0, 0, 1.5, 2)):
        for make in ("raw_decoder", "raw_encoder"):
            for size in ((4, 4), (0, 4)):
                got = []
                for core in (real, ours):
                    c = getattr(core, make)("L", "L")
                    try:
                        got.append(c.setimage(core.new("L", size), extents))
                    except Exception as e:  # noqa: BLE001
                        got.append((type(e), words(e)))
                assert got[0] == got[1], (extents, make, size)
    for P in (RealImage, OurImage):
        with pytest.raises(ValueError, match="not enough image data"):
            P.frombytes("RGB", (4, 4), b"123")
        with pytest.raises(ValueError, match="unknown raw mode"):
            P.frombytes("RGB", (4, 4), b"1" * 99, "raw", "nope")


def test_big_raster_uses_every_path():
    size = (1031, 777)
    for mode in ("RGB", "RGBA", "L", "I", "I;16", "LA", "CMYK", "1"):
        a, b = both(mode, size, 1)
        same(a, b)
        data = raster(mode, size, 1)
        for kind in (bytearray, memoryview, lambda d: np.frombuffer(d, np.uint8)):
            assert OurImage.frombytes(mode, size, kind(data)).tobytes() == a.tobytes()
    a, b = both("RGB", size)
    for r in ("BGR", "RGBX", "XBGR", "RGB;L", "G"):
        assert a.tobytes("raw", r) == b.tobytes("raw", r)
    assert a.tobytes("raw", "BGR", 4000, -1) == b.tobytes("raw", "BGR", 4000, -1)
