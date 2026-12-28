"""JPEG decoding and encoding against Pillow's libjpeg-turbo: every pixel, and every byte written."""
from __future__ import annotations

import glob
import io
import os

import numpy as np
import PIL.Image as RealImage
import PIL.ImageFile as RealImageFile
import pytest
import turboimg.Image as OurImage
import turboimg.ImageFile as OurImageFile

PILLOW, SHARP = os.environ["PILLOW_SRC"], os.environ["SHARP_SRC"]
FILES = sorted(
    f for root in (PILLOW + "/Tests/images", SHARP + "/test/fixtures")
    for ext in ("jpg", "jpeg", "JPG", "mpo") for f in glob.glob(f"{root}/**/*.{ext}", recursive=True))
_BANDS = {"L": 1, "RGB": 3, "YCbCr": 3, "CMYK": 4}


def pixels(im) -> np.ndarray:
    """Pixels without the padding byte, read straight from memory so no other codec is involved."""
    w, h = im.size
    n = _BANDS[im.mode]
    if isinstance(im, RealImage.Image):
        return np.frombuffer(im.tobytes(), np.uint8).reshape(h, w, n)
    a = np.frombuffer(im.im.view(), np.uint8).reshape(h, w, -1)
    return a[..., :n].copy()


def load(lib, data, draft=None, truncated=False):
    """The decoded pixels, or the error text."""
    files = RealImageFile if lib is RealImage else OurImageFile
    files.LOAD_TRUNCATED_IMAGES = truncated
    try:
        with lib.open(io.BytesIO(data)) as im:
            if draft:
                im.draft(*draft)
            im.load()
            return pixels(im)
    except (OSError, SyntaxError, lib.DecompressionBombError) as e:
        text = str(e)
        return type(e).__name__ + " " + ("truncated" if "bytes not processed" in text else "" if "0x" in text else text)
    finally:
        files.LOAD_TRUNCATED_IMAGES = False


def check(data, what="", **kw):
    a, b = load(RealImage, data, **kw), load(OurImage, data, **kw)
    if isinstance(a, str) or isinstance(b, str):
        assert isinstance(a, str) and isinstance(b, str) and a == b, f"{what}: Pillow {a!r:.80}, ours {b!r:.80}"
        return
    assert a.shape == b.shape, what
    if (a != b).any():
        y, x, c = np.argwhere(a != b)[0]
        raise AssertionError(f"{what} {a.shape}: {(a != b).sum()} differ, first at x={x} y={y} band {c}: "
                             f"Pillow {a[y, x]} ours {b[y, x]}")


def picture(w, h, mode="RGB", seed=0) -> RealImage.Image:
    """Smooth shapes with some noise: compresses like a photo, not like static."""
    rng = np.random.default_rng([seed, w, h])
    n = _BANDS[mode]
    y, x = np.mgrid[0:h, 0:w]
    a = np.stack([127 + 90 * np.sin(x / (7 + 5 * c) + c) * np.cos(y / (11 + 3 * c)) for c in range(n)], -1)
    a += rng.normal(0, 12, a.shape) * (x[..., None] > w / 3)
    a[h // 2: h // 2 + 9, w // 4: w // 2] = 255
    a = a.clip(0, 255).astype(np.uint8)
    return RealImage.fromarray(a[..., 0] if n == 1 else a, mode)


def encoded(im, **kw) -> bytes:
    f = io.BytesIO()
    im.save(f, "JPEG", **kw)
    return f.getvalue()


@pytest.mark.parametrize("path", FILES, ids=lambda p: os.path.basename(p))
def test_fixture(path):
    data = open(path, "rb").read()
    check(data, path)


@pytest.mark.parametrize("path", FILES[::3], ids=lambda p: os.path.basename(p))
@pytest.mark.parametrize("scale", (2, 4, 8))
def test_fixture_draft(path, scale):
    data = open(path, "rb").read()
    try:
        w, h = RealImage.open(io.BytesIO(data)).size
    except Exception:
        pytest.skip("not an image to Pillow either")
    check(data, path, draft=(None, (max(1, w // scale), max(1, h // scale))))


@pytest.mark.parametrize("subsampling", (0, 1, 2))
@pytest.mark.parametrize("progressive", (False, True))
@pytest.mark.parametrize("quality", (5, 50, 75, 95, 100))
def test_generated(subsampling, progressive, quality):
    for w, h in ((1, 1), (2, 3), (5, 40), (16, 16), (17, 33), (31, 15), (133, 77), (640, 481)):
        for kw in ({}, {"restart_marker_blocks": 3}, {"restart_marker_rows": 1}):
            data = encoded(picture(w, h), quality=quality, subsampling=subsampling, progressive=progressive, **kw)
            check(data, f"{w}x{h} {kw}")


@pytest.mark.parametrize("mode", ("L", "RGB", "CMYK", "YCbCr"))
@pytest.mark.parametrize("scale", (1, 2, 4, 8))
@pytest.mark.parametrize("subsampling", (0, 1, 2))
def test_scales(mode, scale, subsampling):
    for w, h in ((8, 8), (9, 17), (50, 35), (331, 254)):
        for progressive in (False, True):
            data = encoded(picture(w, h, mode), subsampling=subsampling, progressive=progressive, quality=85)
            check(data, f"{w}x{h}", draft=(None, (max(1, w // scale), max(1, h // scale))))
            if mode == "RGB":
                check(data, f"{w}x{h} as L", draft=("L", (max(1, w // scale), max(1, h // scale))))


def _damage(data, seed):
    rng = np.random.default_rng(seed)
    sos = data.index(b"\xff\xda")
    b = bytearray(data)
    kind = seed % 4
    at = int(rng.integers(sos + 14, len(b) - 2))
    if kind == 0:
        b[at] ^= 1 << int(rng.integers(8))
    elif kind == 1:
        del b[at:]
    elif kind == 2:
        b[at:at + 2] = bytes((0xFF, int(rng.integers(0xC0, 0x100))))
    else:
        del b[at:at + int(rng.integers(1, 300))]
    return bytes(b)


@pytest.mark.parametrize("kw", ({}, {"progressive": True}, {"restart_marker_rows": 1}, {"restart_marker_blocks": 5, "progressive": True}),
                         ids=("baseline", "progressive", "restarts", "progressive-restarts"))
@pytest.mark.parametrize("truncated", (False, True))
def test_damaged(kw, truncated):
    data = encoded(picture(200, 150), quality=80, **kw)
    for seed in range(60):
        check(_damage(data, seed), f"seed {seed}", truncated=truncated)
