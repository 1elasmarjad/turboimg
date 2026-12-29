"""JPEG decoding and encoding against Pillow's libjpeg-turbo: every pixel, and every byte written."""
from __future__ import annotations

import glob
import io
import os
import shutil

import numpy as np
import PIL.Image as RealImage
import PIL.ImageFile as RealImageFile
import pytest
import turboimg.Image as OurImage
import turboimg.ImageFile as OurImageFile

PILLOW, SHARP = os.environ["PILLOW_SRC"], os.environ.get("SHARP_SRC", os.path.expanduser("~/ti/sharp-src"))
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


@pytest.mark.parametrize("truncated", (False, True))
def test_damaged_in_bands(truncated):
    """Large enough for many threads, which then paint rows before they get to the damage."""
    data = encoded(picture(700, 500), quality=85)
    for seed in range(20):
        check(_damage(data, seed), f"seed {seed}", truncated=truncated)


@pytest.mark.parametrize("progressive", (False, True))
@pytest.mark.parametrize("subsampling", (0, 2))
@pytest.mark.parametrize("scale", (1, 2, 4, 8))
def test_wild_tables(progressive, subsampling, scale):
    """Quantisers of 0 and 255 side by side: products vanish or leave 16 bits, and libjpeg's shortcuts show."""
    with RealImage.open(PILLOW + "/Tests/images/hopper.ppm") as im:
        b = io.BytesIO()
        im.save(b, "JPEG", quality=92, subsampling=subsampling, progressive=progressive)
    data = b.getvalue()
    rng = np.random.default_rng(scale)
    for _ in range(12):
        hurt = bytearray(data)
        at = data.find(b"\xff\xdb")
        while at >= 0:
            hurt[at + 5:at + 69] = rng.choice((0, 1, 16, 255), 64, p=(0.4, 0.3, 0.1, 0.2)).astype(np.uint8).tobytes()
            hurt[at + 5] = 255
            at = data.find(b"\xff\xdb", at + 60)
        check(bytes(hurt), draft=("RGB", (128 // scale, 128 // scale)))


def test_scan_header_ending_in_ff():
    """The byte before the scan's data is not part of a stuffed pair."""
    data = encoded(picture(300, 200, "L"), quality=80)
    at = data.index(b"\xff\xda") + 9
    check(data[:at] + b"\xff" + data[at + 1:])


def _lossless(w, h, sampling, **kw):
    import jpeg_lossless
    mh, mv = max(s[0] for s in sampling), max(s[1] for s in sampling)
    a = np.asarray(picture(w, h, "CMYK" if len(sampling) == 4 else "RGB"))
    planes = [a[:: mv // v, :: mh // hh, i][: -(-h * v // mv), : -(-w * hh // mh)].tolist() for i, (hh, v) in enumerate(sampling)]
    return jpeg_lossless.write(planes, w, h, sampling, **kw)


@pytest.mark.parametrize("predictor", range(9))
@pytest.mark.parametrize("drop", (0, 2))
@pytest.mark.parametrize("sampling", (((1, 1),), ((1, 1),) * 3, ((2, 2), (1, 1), (1, 1)), ((2, 1), (1, 1), (1, 1)), ((1, 1),) * 4), ids=str)
def test_lossless(predictor, drop, sampling):
    for w, h in ((1, 1), (17, 9), (40, 33)):
        for kw in ({}, {"restart_rows": 2}, {"interleaved": False}, {"adobe": 0}, {"adobe": 1}, {"jfif": True}):
            data = _lossless(w, h, sampling, predictor=predictor, drop=drop, **kw)
            check(data, f"{w}x{h} {kw}")
    check(data, "draft", draft=(None, (5, 5)))


@pytest.mark.parametrize("truncated", (False, True))
def test_lossless_damaged(truncated):
    for restart_rows in (0, 3):
        data = _lossless(60, 40, ((1, 1),) * 3, predictor=4, restart_rows=restart_rows)
        for seed in range(60):
            check(_damage(data, seed), f"seed {seed}", truncated=truncated)


def check_encoded(im, what="", **kw):
    """The same file from both, byte for byte."""
    a = encoded(im, **kw)
    b = encoded(OurImage.frombytes(im.mode, im.size, im.tobytes()), **kw)
    if a != b:
        at = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
        raise AssertionError(f"{what} {im.mode} {im.size} {kw}: {len(a)} and {len(b)} bytes, first difference at {at}")


SIZES = ((1, 1), (7, 9), (16, 16), (17, 31), (64, 8), (257, 33), (640, 479))
MODES = ("L", "RGB", "CMYK", "YCbCr")


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("subsampling", (-1, 0, 1, 2))
@pytest.mark.parametrize("kw", ({}, {"optimize": True}, {"progressive": True}), ids=("plain", "optimize", "progressive"))
def test_encode(mode, subsampling, kw):
    for size in SIZES:
        for quality in (1, 30, 75, 92, 100):
            check_encoded(picture(*size, mode), subsampling=subsampling, quality=quality, **kw)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("kw", ({}, {"optimize": True}, {"progressive": True}), ids=("plain", "optimize", "progressive"))
def test_encode_restarts(mode, kw):
    for size in SIZES:
        for how in ({"restart_marker_blocks": 1}, {"restart_marker_blocks": 7}, {"restart_marker_rows": 1}, {"restart_marker_rows": 3}):
            check_encoded(picture(*size, mode), **how, **kw)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("smooth", (1, 30, 100))
def test_encode_smooth(mode, smooth):
    for size in SIZES:
        for subsampling in (0, 1, 2):
            check_encoded(picture(*size, mode), smooth=smooth, subsampling=subsampling)


def test_encode_options():
    im = picture(150, 90)
    steep = [[min(65535, 1 + i * i * (t + 1)) for i in range(64)] for t in range(4)]
    for n in range(1, 5):
        for kw in ({}, {"quality": 60}, {"optimize": True}, {"progressive": True}):
            check_encoded(im, qtables=steep[:n], **kw)
            check_encoded(im.convert("CMYK"), qtables=steep[:n], **kw)
    for kw in ({"dpi": (72, 300)}, {"comment": b"hello"}, {"exif": b"Exif\0\0II*\0"}, {"icc_profile": b"x" * 70000}, {"streamtype": 1},
               {"streamtype": 2}, {"streamtype": 2, "optimize": True}, {"extra": b"\xff\xe5\0\4ab"}, {"keep_rgb": True},
               {"keep_rgb": True, "progressive": True}, {"dpi": (10, 20), "keep_rgb": True}, {"quality": "web_high"}):
        check_encoded(im, **kw)
    with pytest.raises(OSError):
        encoded(OurImage.new("RGB", (8, 8)), keep_rgb=True, subsampling=1)


@pytest.mark.parametrize("fill", (0, 77, None), ids=("black", "flat", "noise"))
@pytest.mark.parametrize("kw", ({}, {"optimize": True}, {"progressive": True}, {"progressive": True, "restart_marker_rows": 2}),
                         ids=("plain", "optimize", "progressive", "progressive-restarts"))
def test_encode_extremes(fill, kw, monkeypatch):
    """Nothing at all to code, where runs of empty blocks span the image, and nothing but detail."""
    # Pillow gives libjpeg one buffer and fails when the file outgrows it. Ours has no such limit.
    monkeypatch.setattr(RealImageFile, "MAXBLOCK", 1 << 25)
    size = (1700, 1400)
    raw = np.random.default_rng(3).bytes(size[0] * size[1] * 3) if fill is None else bytes([fill]) * (size[0] * size[1] * 3)
    im = RealImage.frombytes("RGB", size, raw)
    for quality in (75, 100):
        check_encoded(im, quality=quality, subsampling=0, **kw)


@pytest.mark.parametrize("path", FILES[::7], ids=lambda p: os.path.basename(p))
def test_encode_fixture(path):
    try:
        with RealImage.open(path) as im:
            im.load()
    except (OSError, SyntaxError, RealImage.DecompressionBombError):
        pytest.skip("Pillow can't read it")
    im = RealImage.frombytes(im.mode, im.size, im.tobytes())
    for kw in ({}, {"quality": 95, "optimize": True}, {"progressive": True}):
        check_encoded(im, **kw)


def test_encode_to_file(tmp_path):
    """A real file takes another way out of the encoder."""
    im = picture(500, 300)
    im.save(tmp_path / "a.jpg", quality=90)
    OurImage.frombytes("RGB", im.size, im.tobytes()).save(tmp_path / "b.jpg", quality=90)
    assert (tmp_path / "a.jpg").read_bytes() == (tmp_path / "b.jpg").read_bytes()


def test_kernels_match_twins():
    """The hand-written kernels and the Blood code that replaces them elsewhere give the same results."""
    import jpeg_twins as twins
    if shutil.which("blood", path=os.path.expanduser("~/.blood/bin") + ":" + os.environ["PATH"]) is None:
        pytest.skip("needs the Blood compiler")
    assert sorted(n for g in twins.GROUPS.values() for n in g) == twins.kernels()
    ours, theirs = twins.run("digest"), twins.run("digest", twins.library(twins.kernels(), "none"))
    assert len(ours) > 100
    assert [k for k in ours if ours[k] != theirs[k]] == []
