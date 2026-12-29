"""Pixel access, putdata, palettes, buffers shared with numpy and Arrow, and storage settings."""
from __future__ import annotations

import array
import gc
import random

import numpy as np
import PIL.Image as RealImage
import pytest
import turboimg.Image as OurImage
from parity import MODES, both, same
from test_paste import attempt, whole
from turboimg._core import storage

real, ours = RealImage.core, OurImage.core
ACCESS_MODES = MODES + ("I;16B", "I;16L")


class Intish:
    def __int__(self):
        return 2


SPOTS = [
    (0, 0), (2, 3), (-1, -1), (-7, -5), (6, 4), (7, 0), (0, 5), (-8, 0), (1.9, 2.2), (-0.5, 0), (True, 1), (Intish(), 1),
    [1, 2], (1,), (1, 2, 3), 5, "ab", ("a", 1), (None, 1), (np.int64(3), np.int32(1)), (np.float32(1.5), 1),
]
COLOURS = [
    0, 7, 255, 256, -1, 70000, 2**31, -(2**31) - 1, 2**40, 2**70, 1.5, True, "x", None, (5,), (1, 2), (1, 2, 3), (1, 2, 3, 4),
    (1, 2, 3, 4, 5), (300, -4, 9), (1.5, 2, 3), [1, 2, 3], (), (2**40, 1), (1, 2**40, 1), (2**70, 1, 1),
]


@pytest.mark.parametrize("mode", ACCESS_MODES)
def test_read(mode):
    a, b = both(mode, (7, 5))
    pa, pb = a.im.pixel_access(0), b.im.pixel_access(0)
    for _ in range(2):  # the second round has its views ready
        for xy in SPOTS:
            attempt(lambda: pa[xy], lambda: pb[xy])
            attempt(lambda: a.im.getpixel(xy), lambda: b.im.getpixel(xy))
            attempt(lambda: a.getpixel(xy), lambda: b.getpixel(xy))
    for y in range(5):
        for x in range(7):
            va, vb = pa[x, y], pb[x, y]
            assert va == vb and type(va) is type(vb)
            assert b.im.getpixel((x, y)) == va
    attempt(lambda: a.im.getpixel(), lambda: b.im.getpixel())


@pytest.mark.parametrize("mode", ACCESS_MODES)
def test_write(mode):
    a, b = both(mode, (7, 5))
    pa, pb = a.im.pixel_access(0), b.im.pixel_access(0)
    kept = b.im.copy()
    before = whole(kept)

    def put(p, xy, c):
        p[xy] = c

    for colour in COLOURS * 2:
        for xy in ((1, 2), (-1, -1), (9, 9)):
            attempt(lambda: put(pa, xy, colour), lambda: put(pb, xy, colour))
            attempt(lambda: a.im.putpixel((2, 2), colour), lambda: b.im.putpixel((2, 2), colour))
            assert whole(a.im) == whole(b.im), (mode, colour)
    assert whole(kept) == before
    for xy in SPOTS:
        attempt(lambda: put(pa, xy, 1), lambda: put(pb, xy, 1))
        attempt(lambda: a.im.putpixel(xy, 7), lambda: b.im.putpixel(xy, 7))
        attempt(lambda: a.putpixel(xy, 9), lambda: b.putpixel(xy, 9))
    assert whole(a.im) == whole(b.im)
    ra, rb = a.im.pixel_access(1), b.im.pixel_access(1)
    attempt(lambda: put(ra, (0, 0), 1), lambda: put(rb, (0, 0), 1))


def test_access_follows_the_image():
    """A held accessor sees writes made elsewhere, and copies stay separate."""
    im = OurImage.new("RGB", (4, 4))
    px = im.load()
    assert px[1, 1] == (0, 0, 0)
    twin = im.copy()
    px[1, 1] = (1, 2, 3)
    assert px[1, 1] == im.getpixel((1, 1)) == (1, 2, 3)
    assert twin.getpixel((1, 1)) == (0, 0, 0)
    im.paste((9, 9, 9), (0, 0, 4, 4))
    assert px[1, 1] == (9, 9, 9)
    px[0, 0] = (1, 1, 1)
    assert im.getpixel((0, 0)) == (1, 1, 1)
    grey = OurImage.new("L", (4, 4), 5)
    p = grey.load()
    assert p[0, 0] == 5
    other = grey.copy()
    p[0, 0] = 6
    assert (other.getpixel((0, 0)), grey.getpixel((0, 0))) == (5, 6)


@pytest.mark.parametrize("mode", ACCESS_MODES)
def test_sequence(mode):
    a, b = both(mode, (7, 5))
    assert len(a.im) == len(b.im) == 35
    assert tuple(a.im) == tuple(b.im)
    assert [a.im[i] for i in range(35)] == [b.im[i] for i in range(35)]
    for i in (-1, 35, -36, 1000):
        attempt(lambda: a.im[i], lambda: b.im[i])
    assert tuple(RealImage.new(mode, (0, 3)).im) == tuple(OurImage.new(mode, (0, 3)).im) == ()
    it = iter(b.im)
    first = next(it)
    del b
    gc.collect()
    assert first == a.im[0]
    assert next(it) == a.im[1]


@pytest.mark.parametrize("mode", ACCESS_MODES)
def test_putdata(mode):
    bands = real.new(mode, (1, 1)).bands
    n = 35
    rng = np.random.default_rng(2)
    ints = rng.integers(-300, 70000, n).tolist()
    small = rng.integers(0, 256, n).tolist()
    tuples = [tuple(r) for r in rng.integers(0, 256, (n, max(bands, 2))).tolist()]
    wide = [tuple(r) for r in rng.integers(-9, 300, (n, max(bands, 2))).tolist()]
    datas = [
        ints, small, small[:9], tuple(small), bytes(small), bytes(small[:11]), bytearray(small), [v + 0.7 for v in small],
        [v * 1e9 for v in ints], [float("nan"), float("inf"), -float("inf"), -0.0], small[:5] + ["x"] + small[:3], small[:5] + [(1, 2)],
        tuples, wide, tuples[:6] + [(1,)], tuples[:3] + [5, 6], [], (), b"", 5, None, {1: 2}, small * 2, bytes(small * 2),
        np.array(small, np.uint8), np.array(ints, np.int32), np.array(small, np.float32), array.array("i", ints), range(n),
        [t + (9,) for t in tuples], [True, False], "abc", [(1, 2, 3, 4)] * 4, [(1, 2, 3)] * 4,
    ]
    for data in datas:
        for args in ((), (2.0,), (1.0, 7.0), (-0.5, 100.25)):
            a, b = both(mode, (7, 5), 1)
            kept = b.im.copy()
            before = whole(kept)
            attempt(lambda: a.im.putdata(data, *args), lambda: b.im.putdata(data, *args))
            assert whole(a.im) == whole(b.im), (mode, data, args)
            assert whole(kept) == before


@pytest.mark.parametrize("mode", ACCESS_MODES)
def test_putdata_oddities(mode):
    """Long plain lists with a few items that aren't, which must stop or slow the fast loops at the right place."""
    rng = random.Random(4)
    bands = real.new(mode, (1, 1)).bands
    many = [0, 255, 256, -1, 70000, 2**31, 2**70, -0.0, 1e300, float("nan"), True, np.uint8(4), np.float64(2.5), Intish()]
    for round_ in range(60):
        if bands == 1:
            data = [rng.random() * 300 if mode == "F" and round_ % 3 else rng.randrange(256) for _ in range(35 * 29)]
        else:
            data = [tuple(rng.randrange(256) for _ in range(bands)) for _ in range(35 * 29)]
        for _ in range(rng.choice((0, 1, 2, 40))):
            at = rng.randrange(len(data))
            if bands > 1 and not isinstance(data[at], tuple):
                continue
            if bands == 1:
                data[at] = rng.choice(many if rng.random() < 0.95 else ["x", None, (1,)])
            else:
                item = list(data[at])
                item[rng.randrange(len(item))] = rng.choice(many)
                data[at] = tuple(item) if rng.random() < 0.95 else rng.choice([tuple(item[1:]), item, 5, None])
        a, b = both(mode, (35, 29), 1)
        source = tuple(data) if round_ % 4 == 0 else data
        attempt(lambda: a.im.putdata(source), lambda: b.im.putdata(source))
        assert whole(a.im) == whole(b.im), (mode, round_)


PALETTES = [("RGB", "RGB", 768), ("RGB", "RGB", 30), ("RGB", "BGR", 768), ("RGB", "RGBX", 1024), ("RGBA", "RGBA", 1024),
            ("RGBA", "BGRA", 64), ("RGB", "RGB;L", 768), ("RGB", "BGRX", 1024), ("CMYK", "CMYK", 1024), ("RGB", "RGB", 0),
            ("RGB", "RGB", 771), ("RGB", "P;2L", 8), ("L", "L", 100), ("RGB", "nope", 3), ("nope", "RGB", 3), ("RGB", "RGB;15", 100),
            ("RGB", "R", 256), ("P", "P;4", 20), ("RGBA", "RGBA", 1023), ("I;16", "I;16", 512)]


@pytest.mark.parametrize("mode", ("L", "LA", "P", "PA", "RGB", "1"))
def test_palettes(mode):
    rng = np.random.default_rng(3)
    for pmode, raw, n in PALETTES:
        a, b = both(mode, (7, 5))
        data = rng.integers(0, 256, n, np.uint8).tobytes()
        attempt(lambda: a.im.putpalette(pmode, raw, data), lambda: b.im.putpalette(pmode, raw, data))
        assert a.im.mode == b.im.mode
        for step in range(3):
            attempt(lambda: a.im.getpalettemode(), lambda: b.im.getpalettemode())
            for args in ((), ("RGB", "RGB"), ("RGBA", "RGBA"), ("RGB", "BGR"), ("RGB", "RGBX"), ("RGB", "RGB;L"), ("CMYK", "CMYK"),
                         ("L", "L"), ("CMYK", "RGB"), ("RGB", "zz"), ("RGBA", "A"), ("1", "1"), ("I", "I;16B")):
                got = attempt(lambda: a.im.getpalette(*args), lambda: b.im.getpalette(*args))
                assert got is None or got[0] == got[1], (pmode, raw, args)
            if step == 0:
                for i, v in ((3, 0), (255, 300), (256, 1), (-1, 1)):
                    attempt(lambda: a.im.putpalettealpha(i, v), lambda: b.im.putpalettealpha(i, v))
            elif step == 1:
                for v in (b"\1\2\3", bytes(range(256)), bytes(257), b""):
                    attempt(lambda: a.im.putpalettealphas(v), lambda: b.im.putpalettealphas(v))
    same(*both(mode, (9, 9)))


@pytest.mark.parametrize("mode", MODES)
def test_numpy(mode):
    a, b = both(mode, (31, 17), 2)
    x, y = np.asarray(a), np.asarray(b)
    assert (x.shape, x.dtype) == (y.shape, y.dtype)
    np.testing.assert_array_equal(x, y)
    assert not y.flags.writeable
    was = y.copy()
    b.paste(b.crop((3, 3, 20, 15)), (0, 0))  # the array keeps what it saw
    b.putpixel((0, 0), b.getpixel((9, 9)))
    np.testing.assert_array_equal(was, y)
    held = np.asarray(OurImage.new("L", (500, 500), 7))
    gc.collect()
    OurImage.new("L", (500, 500), 9)
    assert (held == 7).all()


def test_fromarray():
    rng = np.random.default_rng(5)
    for shape, dtype in (((9, 7), np.uint8), ((9, 7, 2), np.uint8), ((9, 7, 3), np.uint8), ((9, 7, 4), np.uint8), ((9, 7), np.int32),
                         ((9, 7), np.float32), ((9, 7), np.uint16), ((9, 7), ">u2"), ((9, 7), np.float64), ((9, 7), bool), ((9, 7), np.int16)):
        arr = rng.integers(0, 2 if dtype is bool else 100, shape).astype(dtype)
        for view in (arr, arr[::-1], arr[:, ::2], np.asfortranarray(arr)):
            a, b = RealImage.fromarray(view), OurImage.fromarray(view)
            same(a, b)


def test_map_buffer():
    data = np.random.default_rng(6).integers(0, 256, 4000, np.uint8).tobytes()
    for mode in ("L", "P", "RGBX", "RGBA", "CMYK", "I;16", "I;16B"):
        for size in ((10, 9), (1, 1), (7, 1)):
            for stride in (0, 3, 40, 47):
                for ystep in (1, -1, 0):
                    for at in (0, 5, 3990):
                        for kind in (bytes, bytearray):
                            args = kind(data), size, "raw", at, (mode, stride, ystep)
                            got = attempt(lambda: real.map_buffer(*args), lambda: ours.map_buffer(*args))
                            if got:
                                assert whole(got[0]) == whole(got[1]), (mode, size, stride, ystep, at)
                                assert got[0].readonly == got[1].readonly
    attempt(lambda: real.map_buffer(5, (1, 1), "raw", 0, ("L", 0, 1)), lambda: ours.map_buffer(5, (1, 1), "raw", 0, ("L", 0, 1)))
    for core in (real, ours):  # a writable buffer is written through
        room = bytearray(16)
        core.map_buffer(room, (4, 4), "raw", 0, ("L", 0, 1)).putpixel((1, 0), 9)
        assert room[1] == 9
    room = bytearray(b"\5" * 64)
    im = ours.map_buffer(room, (4, 4), "raw", 0, ("RGBA", 0, 1))
    twin = im.copy()
    room[0] = 1
    assert (im.getpixel((0, 0))[0], twin.getpixel((0, 0))[0]) == (1, 5)


def test_storage_settings():
    calls = [("set_alignment", v) for v in (0, -1, 3, 129, 256, 64, 1)]
    calls += [("set_block_size", v) for v in (0, -1, 5000, 8192)] + [("set_blocks_max", v) for v in (-1, 7, 0)]
    try:
        for name, v in calls:
            attempt(lambda: getattr(real, name)(v), lambda: getattr(ours, name)(v))
            get = name.replace("set_", "get_")
            assert getattr(real, get)() == getattr(ours, get)()
        for core in (real, ours):
            core.set_block_size(4096)
            core.set_blocks_max(20)
            core.clear_cache()
            core.reset_stats()
        logs = []
        for P in (RealImage, OurImage):
            log = []
            for step in range(4):
                im = P.new("RGB", (100, 100))
                log.append(P.core.get_stats())
                del im
                log.append(P.core.get_stats())
            P.core.clear_cache(3)
            log.append(P.core.get_stats())
            logs.append([{k: v for k, v in s.items() if k != "reallocated_blocks"} for s in log])
        assert logs[0] == logs[1]
    finally:
        for core in (real, ours):
            core.set_alignment(1)
            core.set_block_size(16 << 20)
            core.set_blocks_max(0)
            core.clear_cache()
        # Reading the statistics turns waiting images off for good, which later tests are about.
        storage._counting = False
        storage._update()
    for core in (real, ours):
        assert not core.new("L", (3, 3)).isblock()
        assert core.new_block("L", (3, 3)).isblock()


def test_arrow_between_libraries():
    for mode in MODES:
        a, b = both(mode, (31, 17), 3)
        for maker, taker in ((a, OurImage), (b, RealImage), (b, OurImage)):
            got = taker.fromarrow(maker, mode, maker.size)
            assert whole(got.im) == whole(a.im), mode
            assert got.readonly == 1
            del got
        keep = OurImage.fromarrow(b, mode, b.size)
        old = whole(a.im)
        b.im.paste(b.im.getpixel((1, 1)), (0, 0, 31, 17))
        del b
        gc.collect()
        assert whole(keep.im) == old
