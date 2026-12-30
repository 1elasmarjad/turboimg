"""WebP against Pillow. Decoding must give the same bytes. Encoding can't, as our encoder isn't libwebp's:
there the pixels, the frames and the metadata are compared, and quality and size for lossy files."""
import glob
import io
import os
import random
import struct

import numpy as np
import PIL._webp as real
import PIL.Image as RI
import pytest
import turboimg._webp as ours
import turboimg.Image as OI

IMAGES = os.path.join(os.environ["PILLOW_SRC"], "Tests", "images")
FILES = sorted(glob.glob(os.path.join(IMAGES, "**", "*.webp"), recursive=True))
SIZES = [(1, 1), (2, 3), (16, 16), (17, 33), (64, 1), (130, 97)]
PHOTOS = [f for f in ("hopper.jpg", "flower.jpg") if os.path.exists(os.path.join(IMAGES, f))]


def picture(size, mode, seed=1):
    rng = np.random.default_rng(seed)
    w, h = size
    y, x = np.mgrid[0:h, 0:w]
    a = np.stack([128 + 90 * np.sin(x / 17 + c) + 60 * np.cos(y / 11 + c) for c in range(3)], -1) + rng.normal(0, 5, (h, w, 3))
    a = a.clip(0, 255).astype("uint8")
    if mode == "RGBA":
        alpha = (128 + 160 * np.sin(x / 9) * np.cos(y / 13)).clip(0, 255).astype("uint8")
        a = np.dstack([a, alpha])
    return a


def moving(size, mode, frames, seed):
    """Frames that change in one rectangle at a time, and sometimes not at all."""
    rng = np.random.default_rng(seed)
    out = [picture(size, mode, seed)]
    w, h = size
    for i in range(1, frames):
        a = out[-1].copy()
        if i % 4:
            x, y = rng.integers(0, w), rng.integers(0, h)
            a[y:y + rng.integers(1, h + 1), x:x + rng.integers(1, w + 1)] = rng.integers(0, 256, a.shape[-1])
        out.append(a)
    return out


def save(module, arrays, **options):
    first, *rest = [module.frombytes({3: "RGB", 4: "RGBA"}[a.shape[2]], a.shape[1::-1], a.tobytes()) for a in arrays]
    out = io.BytesIO()
    if rest:
        options |= {"save_all": True, "append_images": rest}
    first.save(out, "WEBP", **options)
    return out.getvalue()


def read(module, data):
    """Everything the decoder module says about a file."""
    try:
        d = module.WebPAnimDecoder(data)
    except OSError as e:
        return str(e)
    out = [d.get_info(), *(d.get_chunk(c) for c in ("ICCP", "EXIF", "XMP "))]
    if out[0][0][0] * out[0][0][1] > 1 << 24:
        return out
    try:
        while True:
            out.append(d.get_next())
    except OSError as e:
        out.append(str(e))
    d.reset()
    try:
        out.append(d.get_next())
    except OSError as e:
        out.append(str(e))
    return out


def shape_of(data):
    """Chunks with their sizes left out, and each animation frame's header."""
    out, at = [], 12
    while at + 8 <= len(data):
        tag, n = data[at:at + 4], struct.unpack("<I", data[at + 4:at + 8])[0]
        body = data[at + 8:at + 8 + n]
        out.append((tag, body[:16] if tag == b"ANMF" else b"" if tag in (b"VP8 ", b"VP8L", b"ALPH") else body))
        at += 8 + n + (n & 1)
    assert at == len(data) and struct.unpack("<I", data[4:8])[0] == len(data) - 8
    return out


@pytest.mark.parametrize("path", FILES, ids=os.path.basename)
def test_fixture(path):
    with open(path, "rb") as f:
        data = f.read()
    assert read(ours, data) == read(real, data)
    if isinstance(read(real, data), str):
        return
    with RI.open(path) as a, OI.open(path) as b:
        assert (a.size, a.mode, a.n_frames, a.info) == (b.size, b.mode, b.n_frames, b.info)
        for i in [*range(a.n_frames), 0]:
            a.seek(i)
            b.seek(i)
            assert a.tobytes() == b.tobytes()
            assert a.info == b.info


@pytest.mark.parametrize("size", SIZES, ids=str)
@pytest.mark.parametrize("mode", ["RGB", "RGBA"])
def test_decode(size, mode):
    a = picture(size, mode)
    for options in (dict(quality=q, method=m) for q, m in ((0, 0), (50, 4), (80, 4), (100, 6))):
        for lossless in (False, True):
            data = save(RI, [a], lossless=lossless, **options)
            assert read(ours, data) == read(real, data), (options, lossless)


ANIMATIONS = [
    dict(lossless=True), dict(lossless=True, minimize_size=True), dict(quality=60), dict(quality=90, kmin=0, kmax=0),
    dict(allow_mixed=True), dict(quality=30, kmin=1, kmax=3), dict(lossless=True, kmin=1, kmax=1),
]


@pytest.mark.parametrize("options", ANIMATIONS, ids=str)
@pytest.mark.parametrize("mode", ["RGB", "RGBA"])
def test_decode_animation(options, mode):
    for i, size in enumerate(((16, 16), (37, 21), (130, 97))):
        data = save(RI, moving(size, mode, 9, i), duration=[*range(10, 100, 10)], loop=i, background=(1, 2, 3, 4), **options)
        assert read(ours, data) == read(real, data)


def test_changing_a_frame_leaves_the_next_alone():
    data = save(RI, moving((60, 40), "RGBA", 5, 3), lossless=True, exact=True)
    with RI.open(io.BytesIO(data)) as a, OI.open(io.BytesIO(data)) as b:
        for i in range(a.n_frames):
            a.seek(i)
            b.seek(i)
            assert a.tobytes() == b.tobytes()
            for im in (a, b):
                im.paste((9, 9, 9, 9), (0, 0, 60, 40))


def damage(rng, data):
    """Breaks the container, not the compressed pixels."""
    b, how = bytearray(data), rng.randrange(5)
    if how == 0:
        del b[rng.randrange(len(b)):]
    elif how == 1:
        for _ in range(rng.randrange(1, 4)):
            b[rng.randrange(min(len(b), 40))] = rng.randrange(256)
    elif how == 2:
        b += rng.randbytes(rng.randrange(1, 20))
    elif how == 3:
        del b[rng.randrange(20, len(b)):]
        b[4:8] = struct.pack("<I", len(b) - 8)
    else:
        parts, at = [], 12
        while at + 8 <= len(b):
            n = 8 + (struct.unpack("<I", b[at + 4:at + 8])[0] + 1 & ~1)
            parts.append(b[at:at + n])
            at += n
        i = rng.randrange(len(parts))
        one = parts.pop(i)
        if rng.random() < 0.7:
            for _ in range(rng.randrange(1, 3)):
                parts.insert(rng.randrange(len(parts) + 1), one)
        body = b"".join(parts)
        b = b"RIFF" + struct.pack("<I", len(body) + 4) + b"WEBP" + body
    return bytes(b)


def test_damaged_containers():
    a, b = picture((40, 30), "RGBA"), picture((40, 30), "RGB")
    extra = dict(exif=b"abc", xmp=b"zz", icc_profile=b"12345")
    files = [
        save(RI, [a]), save(RI, [a], **extra), save(RI, [b]), save(RI, [b], lossless=True), save(RI, [a], lossless=True, **extra),
        save(RI, moving((40, 30), "RGBA", 5, 1), **extra), save(RI, moving((40, 30), "RGB", 5, 1), lossless=True),
    ]
    rng = random.Random(4)
    refused = 0
    for i in range(1500):
        data = damage(rng, rng.choice(files))
        want = read(real, data)
        refused += isinstance(want, str)
        assert read(ours, data) == want, i
    assert 300 < refused < 1400


def test_alpha_that_runs_out():
    """A two-level alpha plane with bits missing at its end, where libwebp reads a little on."""
    a = picture((90, 70), "RGBA")
    a[..., 3] = np.where(np.add.outer(np.arange(70) // 9, np.arange(90) // 7) % 3 == 0, 0, 255)
    data = save(RI, [a])
    at = data.index(b"ALPH")
    n, = struct.unpack_from("<I", data, at + 4)
    rng, seen = random.Random(8), set()
    for i in range(3000):
        body = bytearray(data[at + 8:at + 8 + n])
        cut = rng.randrange(max(1, n - 12), n + 1)
        for _ in range(rng.randrange(3)):
            body[rng.randrange(1, cut)] ^= 1 << rng.randrange(8)
        body = bytes(body[:cut])
        tail = data[at + 8 + n + (n & 1):]
        whole = data[12:at] + b"ALPH" + struct.pack("<I", cut) + body + b"\0" * (cut & 1) + tail
        hurt = b"RIFF" + struct.pack("<I", len(whole) + 4) + b"WEBP" + whole
        want = read(real, hurt)
        seen.add(isinstance(want[-1], str))
        assert read(ours, hurt) == want, i
    assert len(seen) == 2


# -- writing -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("size", SIZES, ids=str)
@pytest.mark.parametrize("mode", ["RGB", "RGBA"])
def test_lossless(size, mode):
    a = picture(size, mode)
    for method in (0, 4):
        with RI.open(io.BytesIO(save(OI, [a], lossless=True, exact=True, method=method))) as im:
            assert (np.asarray(im.convert(mode)) == a).all()
        with RI.open(io.BytesIO(save(OI, [a], lossless=True, method=method))) as im:
            out = np.asarray(im.convert(mode))
            seen = a[..., 3] > 0 if mode == "RGBA" else np.ones(a.shape[:2], bool)
            assert (out[seen] == a[seen]).all()
            assert mode == "RGB" or (out[..., 3] == a[..., 3]).all()


@pytest.mark.parametrize("name", PHOTOS)
@pytest.mark.parametrize("method", [4, 6])
def test_lossless_is_as_small_as_libwebp(name, method):
    with RI.open(os.path.join(IMAGES, name)) as im:
        for im in (im.convert("RGB"), im.convert("RGB").quantize(24).convert("RGB")):
            want, got = (save(m, [np.asarray(im)], lossless=True, method=method) for m in (RI, OI))
            assert len(got) < len(want) * 1.05


@pytest.mark.parametrize("size", SIZES, ids=str)
@pytest.mark.parametrize("alpha_quality", [100, 90, 50, 0])
def test_lossy_alpha(size, alpha_quality):
    """Alpha survives as libwebp keeps it, levels and all."""
    a = picture(size, "RGBA")
    want, got = (RI.open(io.BytesIO(save(m, [a], alpha_quality=alpha_quality))).convert("RGBA") for m in (RI, OI))
    assert want.getchannel("A").tobytes() == got.getchannel("A").tobytes()


def psnr(a, b):
    return 10 * np.log10(255**2 / max(1e-3, ((np.asarray(a, float) - np.asarray(b, float)) ** 2).mean()))


@pytest.mark.parametrize("name", PHOTOS)
@pytest.mark.parametrize("quality", [10, 50, 80, 95])
@pytest.mark.parametrize("method", [4, 5, 6])
def test_lossy_is_as_good_as_libwebp(name, quality, method):
    with RI.open(os.path.join(IMAGES, name)) as im:
        a = np.asarray(im.convert("RGB"))
    want, got = (save(m, [a], quality=quality, method=method) for m in (RI, OI))
    assert len(got) < len(want) * 1.05
    with RI.open(io.BytesIO(want)) as x, RI.open(io.BytesIO(got)) as y:
        assert psnr(y, a) > psnr(x, a) - 0.2


@pytest.mark.parametrize("mode", ["RGB", "RGBA"])
@pytest.mark.parametrize("options", [{}, dict(exif=b"Exif\0\0ab"), dict(xmp=b"<x/>", icc_profile=b"123"), dict(lossless=True, xmp="é")], ids=str)
def test_container(mode, options):
    a = picture((40, 30), mode)
    assert shape_of(save(OI, [a], **options)) == shape_of(save(RI, [a], **options))


@pytest.mark.parametrize("mode", ["RGB", "RGBA"])
def test_animation_frames(mode):
    """Lossless frames land in the same places, for the same times, and add up to the same pictures."""
    for i, size in enumerate(((16, 16), (37, 21), (130, 97))):
        for options in (dict(kmin=2**30, kmax=2**31 - 1), dict(kmin=0, kmax=1)):
            arrays = moving(size, mode, 9, i)
            options |= dict(lossless=True, duration=[*range(10, 100, 10)], loop=i, background=(1, 2, 3, 4), xmp=b"x")
            want, got = save(RI, arrays, **options), save(OI, arrays, **options)
            assert shape_of(got) == shape_of(want)
            with RI.open(io.BytesIO(want)) as x, RI.open(io.BytesIO(got)) as y:
                for n in range(x.n_frames):
                    x.seek(n)
                    y.seek(n)
                    p, q = np.asarray(x.convert("RGBA")), np.asarray(y.convert("RGBA"))
                    assert (p[..., 3] == q[..., 3]).all() and (p[p[..., 3] > 0] == q[p[..., 3] > 0]).all()


@pytest.mark.parametrize("options", ANIMATIONS, ids=str)
def test_animation_times(options):
    for mode in ("RGB", "RGBA"):
        arrays = moving((70, 50), mode, 24, 7)
        frames = []
        for m in (RI, OI):
            with RI.open(io.BytesIO(save(m, arrays, duration=40, **options))) as im:
                times = []
                for n in range(im.n_frames):
                    im.seek(n)
                    im.load()
                    times.append((im.info["timestamp"], im.info["duration"]))
                frames.append(times)
        assert frames[0] == frames[1]


def test_long_and_single_frames():
    a = picture((20, 20), "RGBA")
    corner = np.zeros((40, 40, 4), "uint8")
    corner[10:20, 12:30] = 200
    for arrays, options in (
        ([a, a[::-1].copy()], dict(duration=[(1 << 24) - 1, 5])), ([a, a, a[::-1].copy()], dict(duration=[(1 << 24) - 1, 5, 7])),
        ([a, a, a[::-1].copy()], dict(duration=[(1 << 24) - 1, 5, 7], lossless=True)), ([corner, corner], dict(lossless=True)),
        ([corner, corner], dict(quality=70)),
    ):
        assert shape_of(save(OI, arrays, **options)) == shape_of(save(RI, arrays, **options))


def refusal(call):
    try:
        call()
    except Exception as e:
        return type(e), str(e)
    return None


def test_refusals():
    def both(f):
        want, got = refusal(lambda: f(RI, real)), refusal(lambda: f(OI, ours))
        assert want is not None and got == want

    both(lambda m, w: m.new("RGB", (16384, 1)).save(io.BytesIO(), "WEBP"))
    both(lambda m, w: m.new("RGB", (16384, 1)).save(io.BytesIO(), "WEBP", lossless=True))
    both(lambda m, w: m.new("RGB", (4, 4)).save(io.BytesIO(), "WEBP", quality=101))
    both(lambda m, w: m.new("RGB", (4, 4)).save(io.BytesIO(), "WEBP", method=7))
    both(lambda m, w: m.new("RGB", (4, 4)).save(io.BytesIO(), "WEBP", quality="x"))
    # Images whose capsules cross the call need a name: without the C connector nothing else holds them.
    images = {m: [m.new("L", (4, 4)), m.new("RGB", (5, 4))] for m in (RI, OI)}
    both(lambda m, w: w.WebPEncode(images[m][0].getim(), 0, 80, 100, "", 4, 0, "", ""))
    both(lambda m, w: w.WebPAnimEncoder((0, 4), 0, 0, 0, 3, 5, 0, 0))
    both(lambda m, w: w.WebPAnimEncoder((4, 4), 0, 0, 0, 3, 5, 0, 0).assemble("", "", ""))
    both(lambda m, w: w.WebPAnimEncoder((4, 4), 0, 0, 0, 3, 5, 0, 0).add(images[m][1].getim(), 0, 0, 80, 100, 4))
    both(lambda m, w: w.WebPAnimEncoder((4, 4), 0, 0, 0, 3, 5, 0, 0).add(7, 0, 0, 80, 100, 4))
    both(lambda m, w: save(m, [picture((9, 9), "RGB"), picture((9, 9), "RGB", 2)], duration=[-5, 5]))
    both(lambda m, w: save(m, [picture((9, 9), "RGB"), picture((9, 9), "RGB", 2)], loop=65536))


@pytest.mark.parametrize("options", ANIMATIONS + [dict(quality=50, kmin=2, kmax=9)], ids=str)
@pytest.mark.parametrize("mode", ["RGB", "RGBA"])
def test_frames_that_wait_change_nothing(options, mode, monkeypatch):
    """Small frames are decided about later than they come in. Taking them one by one gives the same file."""
    from turboimg._core import webpanim

    frames = moving((130, 97), mode, 24, 5)
    options = dict(duration=[10 + i for i in range(24)], **options)
    early = save(OI, frames, **options)
    monkeypatch.setattr(webpanim, "_SMALL", 0)
    assert save(OI, frames, **options) == early
