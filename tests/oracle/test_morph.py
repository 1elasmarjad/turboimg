"""ImageMorph against Pillow: random and known tables, every size near a vector, every neighbourhood."""
import random

import numpy as np
import PIL._imagingmorph as RealMorph
import PIL.Image as RealImage
import PIL.ImageMorph
import pytest
import turboimg._imagingmorph as OurMorph
import turboimg.Image as OurImage
import turboimg.ImageMorph
from parity import both, same
from test_chops import outcome

rng = np.random.default_rng(1)
LUTS = {
    "random": rng.integers(0, 2, 512, np.uint8).tobytes(),
    "bytes": rng.integers(0, 256, 512, np.uint8).tobytes(),  # apply looks at bit 0, match at all of them
    "even": bytes([0, 2] * 256), "none": bytes(512), "all": b"\1" * 512, "long": b"\1" * 600,
}
SIZES = [(1, 1), (2, 2), (3, 3), (1, 9), (9, 1), (5, 4), (32, 5), (33, 5), (34, 5), (35, 7), (65, 6), (66, 6), (67, 6), (99, 40), (700, 500)]


def compare(lut, a, b):
    out = RealImage.new(a.mode, a.size, 1), OurImage.new(b.mode, b.size, 1)
    assert RealMorph.apply(lut, a.getim(), out[0].getim()) == OurMorph.apply(lut, b.im, out[1].im)
    same(*out)
    out = OurImage.new(b.mode, b.size, 1)
    OurMorph.apply(lut, b.getim(), out.getim())  # through capsules
    assert out.tobytes() == OurImage.frombytes(b.mode, b.size, out.tobytes()).tobytes()
    assert RealMorph.match(lut, a.getim()) == OurMorph.match(lut, b.im) == OurMorph.match(lut, b.getim())
    assert RealMorph.get_on_pixels(a.getim()) == OurMorph.get_on_pixels(b.im) == OurMorph.get_on_pixels(b.getim())


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("mode", ["1", "L", "P"])
@pytest.mark.parametrize("lut", LUTS)
def test_tables(size, mode, lut):
    for seed in range(3):
        compare(LUTS[lut], *both(mode, size, seed))


def test_every_neighbourhood_picks_its_own_entry():
    # 512 blocks of 3x3 with a gap, in a row long enough for the vector loop.
    a = np.zeros((5, 512 * 5), np.uint8)
    for i in range(512):
        a[1:4, i * 5 + 1: i * 5 + 4] = np.array([(i >> k) & 1 for k in range(9)]).reshape(3, 3)
    a, b = (mod.frombytes("L", (512 * 5, 5), a.tobytes()) for mod in (RealImage, OurImage))
    for i in range(512):
        lut = bytes(512 - 1 - i) + b"\1" + bytes(i)
        assert RealMorph.match(lut, a.getim()) == OurMorph.match(lut, b.im)
        assert (511 - i) == 0 or (((511 - i) * 5 + 2, 2) in OurMorph.match(lut, b.im))


@pytest.mark.parametrize("name", ["corner", "dilation4", "dilation8", "erosion4", "erosion8", "edge"])
def test_operators(name):
    a, b = both("1", (301, 199), 1)
    p, t = (mod.ImageMorph.MorphOp(op_name=name) for mod in (PIL, turboimg))
    (n, x), (m, y) = p.apply(a), t.apply(b)
    assert n == m
    same(x, y)
    assert p.match(a) == t.match(b) and p.get_on_pixels(x) == t.get_on_pixels(y)


def test_in_place():
    lut, (_, b) = LUTS["random"], both("L", (80, 40), 1)
    want = OurImage.new("L", b.size)
    OurMorph.apply(lut, b.im, want.im)
    OurMorph.apply(lut, b.im, b.im)
    same(want, b)


def test_errors():
    lut = LUTS["random"]
    ims = {m: [mod.new(m, (4, 4)) for mod in (RealImage, OurImage)] for m in ("L", "RGB", "I", "F", "I;16", "LA")}
    for k, fn in enumerate((RealMorph, OurMorph)):
        for i in ("apply", "match"):
            f = getattr(fn, i)
            for m in ("RGB", "I", "F", "LA"):
                args = [ims[m][k].getim()] + ([ims["L"][k].getim()] if i == "apply" else [])
                with pytest.raises(RuntimeError, match="Unsupported image type"):
                    f(lut, *args)
            args = [ims["L"][k].getim()] * (2 if i == "apply" else 1)
            with pytest.raises(RuntimeError, match="The morphology LUT has the wrong size"):
                f(lut[:511], *args)
            with pytest.raises(TypeError, match="Expected 'Pillow Imaging' Capsule"):
                f(lut, *([3] * len(args)))
        with pytest.raises(TypeError, match="Expected 'Pillow Imaging' Capsule"):
            fn.get_on_pixels(3)
        assert fn.apply(lut, *[(RealImage, OurImage)[k].new("L", (0, 3)).getim()] * 2) == 0
        assert fn.match(lut, (RealImage, OurImage)[k].new("L", (0, 0)).getim()) == []
