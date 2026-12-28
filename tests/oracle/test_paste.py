"""Paste, fill, crop, offset, expand and band operations, over every mode, mask and odd box."""
from __future__ import annotations

import numpy as np
import PIL.Image as RealImage
import pytest
import turboimg.Image as OurImage
from parity import both, MODES, same, words

real, ours = RealImage.core, OurImage.core
MASKS = ("1", "L", "LA", "RGBA", "RGBa", "RGB", "P")
PAD = {"RGB": "RGBX", "YCbCr": "YCbCrX"}


def whole(im) -> bytes:
    """Every stored byte of a core image, padding too."""
    if not im.size[0] or not im.size[1]:
        return b""
    core = ours if isinstance(im, ours.ImagingCore) else real
    if im.mode in ("LAB", "HSV", "LA", "PA", "La"):
        out = b""
        for i in range(im.bands):
            out += whole(im.getband(i))
        return out
    e = core.raw_encoder(im.mode, {**PAD, "1": "L"}.get(im.mode, im.mode))
    e.setimage(im, None)
    return e.encode(im.size[0] * im.size[1] * 4 + 64)[2]


def attempt(*calls):
    """Runs one call per library and compares results or errors."""
    out = []
    for call in calls:
        try:
            r = call()
        except Exception as e:  # noqa: BLE001
            out.append((type(e), words(e)))
        else:
            out.append(r)
    a, b = out
    if type(a) is tuple and type(b) is tuple and a and isinstance(a[0], type):
        assert a == b
        return None
    assert not (type(a) is tuple and a and isinstance(a[0], type)), (a, b)
    assert not (type(b) is tuple and b and isinstance(b[0], type)), (a, b)
    return out


def boxes(rng, w, h, n):
    """Boxes inside, outside, crossing each edge, and covering everything."""
    yield 0, 0, w, h
    yield -3, -2, w + 4, h + 1
    for _ in range(n):
        x, y = int(rng.integers(-w - 3, w + 4)), int(rng.integers(-h - 3, h + 4))
        yield x, y, x + int(rng.integers(0, w + 12)), y + int(rng.integers(0, h + 12))


def random_mask(rng, mode, size, seed):
    a, b = both(mode, size, seed) if size[0] and size[1] else (RealImage.new(mode, size), OurImage.new(mode, size))
    return a.im, b.im


@pytest.mark.parametrize("mode", MODES + ("I;16B",))
@pytest.mark.parametrize("mask", (None, *MASKS))
def test_paste_image(mode, mask):
    rng = np.random.default_rng([MODES.index(mode) if mode in MODES else 99, MASKS.index(mask) if mask else 9])
    for size in ((1, 1), (7, 5), (37, 11), (70, 40)):
        for k, box in enumerate(boxes(rng, *size, 14)):
            a, b = both(mode, size, k)
            part = box[2] - box[0], box[3] - box[1]
            sa, sb = both(mode, part, k + 1) if part[0] and part[1] else (RealImage.new(mode, part), OurImage.new(mode, part))
            args = [()] * 2 if mask is None else [(m,) for m in random_mask(rng, mask, part, k)]
            keep = b.im.copy()
            before = whole(keep)
            attempt(lambda: a.im.paste(sa.im, box, *args[0]), lambda: b.im.paste(sb.im, box, *args[1]))
            assert whole(a.im) == whole(b.im), (mode, mask, size, box)
            assert whole(keep) == before


COLOURS = {1: (0, 200, 255), 2: ((10, 0), (200, 90), 0x80402010, (7,)), 3: ((1, 2, 3), (255, 0, 9, 77), 0x01020304), 4: ((0, 0, 0, 0), (9, 8, 7, 250), (4, 5, 6))}


@pytest.mark.parametrize("mode", MODES + ("I;16B",))
@pytest.mark.parametrize("mask", (None, *MASKS))
def test_paste_colour(mode, mask):
    rng = np.random.default_rng([MODES.index(mode) if mode in MODES else 99, MASKS.index(mask) if mask else 9, 1])
    for size in ((1, 1), (7, 5), (37, 11), (300, 40)):
        for k, box in enumerate(boxes(rng, *size, 14)):
            a, b = both(mode, size, k)
            part = box[2] - box[0], box[3] - box[1]
            args = [()] * 2 if mask is None else [(m,) for m in random_mask(rng, mask, part, k)]
            for colour in COLOURS[a.im.bands]:
                attempt(lambda: a.im.paste(colour, box, *args[0]), lambda: b.im.paste(colour, box, *args[1]))
                assert whole(a.im) == whole(b.im), (mode, mask, size, box, colour)


@pytest.mark.parametrize("mode, mask", [("L", None), ("L", "L"), ("RGBA", "RGBA"), ("RGBA", "RGBa"), ("RGB", None), ("1", "1"), ("L", "1")])
def test_paste_onto_itself(mode, mask):
    """The source, the mask or both are the image being written."""
    size = (23, 17)
    for dx in (-5, 0, 1, 4, 30):
        for dy in (-4, 0, 1, 3):
            box = dx, dy, dx + size[0], dy + size[1]
            if mask is None and dy == 0 and dx != 0:
                continue  # Pillow calls memcpy on overlapping rows here
            a, b = both(mode, size, 4)
            a.im.paste(a.im, box, *([a.im] if mask == mode else []))
            b.im.paste(b.im, box, *([b.im] if mask == mode else []))
            assert whole(a.im) == whole(b.im), (mode, dx, dy)
            if mask == mode:
                colour = a.getpixel((1, 1))
                a, b = both(mode, size, 4)
                (oa, ob) = both(mode, size, 5)
                attempt(lambda: a.im.paste(colour, box, a.im), lambda: b.im.paste(colour, box, b.im))
                assert whole(a.im) == whole(b.im), (mode, dx, dy, "colour")
                a.im.paste(oa.im, box, a.im)
                b.im.paste(ob.im, box, b.im)
                assert whole(a.im) == whole(b.im), (mode, dx, dy, "mask")


def test_paste_errors():
    for args in (
        (("L", (3, 3)), (0, 0, 4, 4), None), (("RGB", (4, 4)), (0, 0, 4, 4), None), (("L", (4, 4)), (0, 0, 4, 4), ("L", (3, 4))),
        (("L", (4, 4)), (0, 0, 4, 4), ("RGB", (4, 4))), (("L", (4, 4)), (9, 9, 13, 13), ("RGB", (4, 4))),
        ("red", (0, 0, 4, 4), None), ((1, 2, 3), (0, 0, 4, 4), None), (1.5, (0, 0, 4, 4), None), (5, (3, 3, 1, 1), None),
    ):
        calls = []
        for core in (real, ours):
            im = core.new("L", (4, 4))
            source = core.new(*args[0]) if isinstance(args[0], tuple) and isinstance(args[0][0], str) else args[0]
            rest = () if args[2] is None else (core.new(*args[2]),)
            calls.append(lambda im=im, source=source, rest=rest: im.paste(source, args[1], *rest))
        attempt(*calls)


@pytest.mark.parametrize("mode", MODES + ("I;16B", "I;16L"))
def test_crop(mode):
    rng = np.random.default_rng(8)
    for size in ((1, 1), (13, 9), (300, 200)):
        a, b = both(mode, size)
        extra = [(0, 1, size[0], size[1]), (0, 0, size[0], max(1, size[1] // 2)), (5, 5, 2, 2)]
        for box in (*boxes(rng, *size, 25), *extra):
            ca, cb = a.im.crop(box), b.im.crop(box)
            assert ca.size == cb.size
            assert whole(ca) == whole(cb), (mode, size, box)
            if mode in ("P", "PA"):
                assert ca.getpalette() == cb.getpalette()
            before = whole(b.im)
            cb.paste(0, (0, 0, *cb.size))  # a crop is its own image
            ca.paste(0, (0, 0, *ca.size))
            assert whole(ca) == whole(cb)
            assert whole(b.im) == before


@pytest.mark.parametrize("mode", MODES)
def test_offset_and_expand(mode):
    for size in ((1, 1), (13, 9), (200, 150)):
        a, b = both(mode, size)
        for d in ((0, 0), (1, 0), (0, 1), (-3, 5), (500, -777)):
            assert whole(a.im.offset(*d)) == whole(b.im.offset(*d)), (mode, size, d)
        for m in (0, 1, 7):
            ea, eb = a.im.expand(m), b.im.expand(m)
            assert ea.size == eb.size
            if mode != "I;16":  # Pillow leaves half of each 16-bit row undefined
                assert whole(ea) == whole(eb), (mode, size, m)
    for m in (-1, 10**6):
        attempt(lambda: a.im.expand(m), lambda: b.im.expand(m))


@pytest.mark.parametrize("mode", MODES + ("I;16B",))
def test_bands(mode):
    for size in ((1, 1), (7, 5), (33, 9), (400, 300), (0, 3)):
        a, b = both(mode, size) if size[0] else (RealImage.new(mode, size), OurImage.new(mode, size))
        got = attempt(lambda: a.im.split(), lambda: b.im.split())
        if got:
            assert [whole(x) for x in got[0]] == [whole(x) for x in got[1]]
            assert [x.mode for x in got[0]] == [x.mode for x in got[1]]
        for band in range(-1, 5):
            got = attempt(lambda: a.im.getband(band), lambda: b.im.getband(band))
            if got:
                assert whole(got[0]) == whole(got[1])
            pa, pb = both("L", size, band + 1) if size[0] else (RealImage.new("L", size), OurImage.new("L", size))
            attempt(lambda: a.im.putband(pa.im, band), lambda: b.im.putband(pb.im, band))
            assert whole(a.im) == whole(b.im), (mode, size, band)
            if a.im.bands > 1:  # Pillow writes past the end of one-band images here
                kept = b.im.copy()
                before = whole(kept)
                for v in (-5, 77, 300):
                    attempt(lambda: a.im.fillband(band, v), lambda: b.im.fillband(band, v))
                    assert whole(a.im) == whole(b.im)
                assert whole(kept) == before
        attempt(lambda: a.im.setalpha(), lambda: b.im.setalpha())
        assert a.im.mode == b.im.mode
        assert whole(a.im) == whole(b.im)


@pytest.mark.parametrize("mode", MODES)
def test_merge(mode):
    for size in ((1, 1), (17, 5), (300, 200)):
        for kinds in (("L",), ("L", "L"), ("L", "L", "L"), ("L",) * 4, ("L", "I", "L"), ("I;16", "L"), (mode,), ("1", "P", "L")):
            pairs = [both(k, size, i) for i, k in enumerate(kinds)]
            got = attempt(lambda: real.merge(mode, *[p[0].im for p in pairs]), lambda: ours.merge(mode, *[p[1].im for p in pairs]))
            if got:
                assert got[0].mode == got[1].mode
                assert whole(got[0]) == whole(got[1]), (mode, size, kinds)


@pytest.mark.parametrize("mode", MODES + ("I;16B", "nope"))
def test_fill(mode):
    for size in ((0, 0), (1, 1), (5, 3), (333, 222)):
        for colour in (0, 1, 255, 300, -4, 0x12345678, 1.5, (1,), (1, 2), (1, 2, 3), (1, 2, 3, 4), None, "x"):
            got = attempt(lambda: real.fill(mode, size, colour), lambda: ours.fill(mode, size, colour))
            if got:
                assert whole(got[0]) == whole(got[1]), (mode, size, colour)


def test_public_calls():
    size = (320, 200)
    for mode in ("L", "RGB", "RGBA", "LA", "P", "I", "F", "CMYK"):
        a, b = both(mode, size, 2)
        la, lb = both("L", size, 3)
        for P, im, m in ((RealImage, a, la), (OurImage, b, lb)):
            im.paste(im.crop((5, 6, 90, 80)), (100, 50))
            im.paste(P.new(mode, (50, 60)), (290, -10))
            im.paste(im.copy(), (0, 0), m)
            if mode in ("L", "RGB", "RGBA"):
                im.paste("red" if mode != "L" else 9, (0, 0, *size), m)
        same(a, b)
        if mode in ("RGB", "RGBA", "LA"):  # the others need `convert`
            a.putalpha(la)
            b.putalpha(lb)
            same(a, b)
            a.putalpha(7)
            b.putalpha(7)
            same(a, b)
