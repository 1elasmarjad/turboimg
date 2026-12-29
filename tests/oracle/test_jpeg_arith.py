"""Arithmetic-coded JPEG files: rare, but Pillow's libjpeg reads them."""
from __future__ import annotations

import arith_jpeg
import numpy as np
import PIL.Image as RealImage
import pytest
import turboimg.Image as OurImage
from test_jpeg import _damage, check, load, picture

pytestmark = pytest.mark.skipif(arith_jpeg.library() is None, reason="needs the libjpeg of Pillow's Linux wheel")

KINDS = {
    "plain": {}, "progressive": {"progressive": True}, "restarts": {"restart": 3}, "scans": {"single": True},
    "progressive restarts": {"progressive": True, "restart": 5}, "scans restarts": {"single": True, "restart": 7},
    "conditioning": {"dc": (1, 4), "ac": 20}, "conditioning progressive": {"dc": (3, 9), "ac": 1, "progressive": True},
}


@pytest.mark.parametrize("sampling", (((1, 1),), ((2, 1),), ((2, 2),), ((1, 1), (1, 1), (2, 1))), ids=str)
@pytest.mark.parametrize("kind", KINDS)
def test_decode(kind, sampling):
    for mode, quality in (("L", 75), ("RGB", 40), ("RGB", 98), ("CMYK", 80)):
        for size in ((1, 1), (17, 9), (150, 101)):
            data = arith_jpeg.encode(picture(*size, mode), quality=quality, sampling=sampling, **KINDS[kind])
            assert not isinstance(load(OurImage, data), str)
            check(data, f"{kind} {mode} {quality} {size}")


@pytest.mark.parametrize("scale", (2, 4, 8))
@pytest.mark.parametrize("kind", ("plain", "progressive"))
def test_draft(kind, scale):
    data = arith_jpeg.encode(picture(203, 150), **KINDS[kind])
    check(data, draft=("RGB", (203 // scale, 150 // scale)))


@pytest.mark.parametrize("truncated", (False, True))
@pytest.mark.parametrize("kind", KINDS)
def test_damaged(kind, truncated):
    for seed in range(60):
        data = arith_jpeg.encode(picture(90, 70, seed=seed), quality=85, **KINDS[kind])
        check(_damage(data, seed), f"seed {seed}", truncated=truncated)


@pytest.mark.parametrize("arith", (False, True))
def test_cut_short(arith):
    """A lone component may still say two samples down. Rows then come through in pairs of blocks."""
    data = arith_jpeg.encode(picture(60, 97, "L"), sampling=((1, 2),), arith=arith)
    for end in range(data.index(b"\xff\xda") + 11, len(data), 23):
        check(data[:end], f"cut at {end}", truncated=True)


def test_longer_than_a_read():
    """Pillow hands libjpeg 64 KB at a time, and its arithmetic decoder can't wait for more, so Pillow fails on
    these. We read them: the pixels are those of the same picture with Huffman codes."""
    im = picture(700, 600)
    for kw in ({}, {"progressive": True}):
        data = arith_jpeg.encode(im, quality=97, **kw)
        assert len(data) > 65536 and isinstance(load(RealImage, data), str)
        ours = load(OurImage, data)
        same = load(OurImage, arith_jpeg.encode(im, quality=97, arith=False, **kw))
        assert np.array_equal(ours, same)
