"""GIF decoding and encoding against Pillow: every fixture frame, damaged streams, and saved bytes."""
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
FILES = sorted(glob.glob(os.path.join(IMAGES, "**", "*.gif"), recursive=True))


def decode(core, data, size, args, chunk, fill=7, extents=None):
    im = core.fill("L", size, fill) if core is real else core.new("L", size)
    if core is not real:
        import ctypes

        ctypes.memset(im.wptr(), fill, im.nbytes)
    d = core.gif_decoder("L", *args)
    d.setimage(im, extents or (0, 0, *size))
    log, b, at = [], b"", 0
    while at < len(data):
        b += data[at:at + chunk]
        at += chunk
        n, err = d.decode(b)
        log.append((n, err))
        if n < 0:
            break
        b = b[n:]
    if core is real:
        e = core.raw_encoder("L", "L", 0, 1)
        e.setimage(im, (0, 0, *size))
        out = b""
        while True:
            _, err, s = e.encode(1 << 20)
            out += s
            if err:
                break
        return log, out
    return log, bytes(im.view())


def stream(size, colours, interlace, seed):
    """LZW data as Pillow writes it, without the frame header."""
    rng = random.Random(seed)
    w, h = size
    px = bytes(rng.randrange(colours) if rng.random() < 0.5 else (i // 7) % colours for i in range(w * h))
    e = real.gif_encoder("L", "L", 8, interlace)
    im = RI.frombytes("L", size, px)
    e.setimage(im.im, (0, 0, w, h))
    out = b""
    while True:
        _, err, s = e.encode(1 << 20)
        out += s
        if err:
            return out + b"\0"


@pytest.mark.parametrize("interlace", [0, 1])
@pytest.mark.parametrize("size", [(1, 1), (3, 2), (2, 9), (17, 33), (300, 200), (900, 700)])
@pytest.mark.parametrize("colours", [1, 3, 256])
def test_streams(size, colours, interlace):
    data = stream(size, colours, interlace, 3)
    for chunk in (1 << 30, 1000, 65536):
        for transparency in (-1, 2):
            args = (8, interlace, transparency)
            assert decode(real, data, size, args, chunk) == decode(ours, data, size, args, chunk)


def test_inside_a_larger_image():
    data = stream((300, 200), 9, 1, 4)
    box = (10, 20, 310, 220)
    a, b = (decode(c, data, (400, 260), (8, 1, 3), 65536, extents=box) for c in (real, ours))
    assert a == b


@pytest.mark.parametrize("seed", range(60))
def test_damaged(seed):
    rng = random.Random(seed)
    size = rng.choice([(40, 30), (300, 200), (700, 600)])
    data = bytearray(stream(size, rng.choice([2, 40, 256]), seed & 1, seed))
    for _ in range(rng.choice([1, 1, 5])):
        data[rng.randrange(len(data))] = rng.randrange(256)
    if seed % 5 == 0:
        del data[rng.randrange(len(data)):]
    data = bytes(data)
    for bits in (8, rng.randrange(-1, 14)):
        for chunk in (1 << 30, 997):
            args = (bits, seed & 1, -1)
            # `end` codes and short data leave Pillow asking for more; stop where the data stops.
            assert decode(real, data, size, args, chunk) == decode(ours, data, size, args, chunk), (bits, chunk)


def encode(core, mode, size, px, bufsize, args, extents=None):
    im = core.new(mode, size)
    if core is real:
        d = core.raw_decoder(mode, mode, 0, 1)
        d.setimage(im, (0, 0, *size))
        d.decode(px)
    else:
        import ctypes

        ctypes.memmove(im.wptr(), px, len(px))
    e = core.gif_encoder(mode, "L" if mode == "1" else mode, *args)
    e.setimage(im, extents or (0, 0, *size))
    out = []
    while True:
        out.append(e.encode(bufsize))
        if out[-1][1]:
            return out


@pytest.mark.parametrize("size", [(1, 1), (1, 40), (3, 2), (17, 33), (300, 200), (900, 700)])
@pytest.mark.parametrize("colours", [1, 3, 256])
def test_encoder_bytes(size, colours):
    rng = random.Random(size[0] + colours)
    w, h = size
    px = bytes(rng.randrange(colours) if rng.random() < 0.3 else (i // 9) % colours for i in range(w * h))
    for bufsize in (65536, 5, 100, 513, 70001):
        for interlace in (0, 1):
            args = (8, interlace)
            assert encode(real, "L", size, px, bufsize, args) == encode(ours, "L", size, px, bufsize, args)


def test_encoder_part_of_an_image():
    px = bytes((x * y) & 255 for y in range(90) for x in range(120))
    box = (7, 9, 101, 80)
    assert encode(real, "P", (120, 90), px, 65536, (8, 1), box) == encode(ours, "P", (120, 90), px, 65536, (8, 1), box)
    assert encode(real, "P", (120, 90), px, 4, (8, 1), box) == encode(ours, "P", (120, 90), px, 4, (8, 1), box)


def saved(I, data, **options):
    """Opens `data` with one library and saves every frame again."""
    from importlib import import_module

    im = I.open(io.BytesIO(data))
    out = io.BytesIO()
    im.save(out, "GIF", save_all=True, **options)
    return out.getvalue()


def frames_file(kind, seed):
    """An animation of noise, moving shapes and still parts, in one of the modes people save."""
    import numpy as np

    rng = np.random.default_rng(seed)
    w, h = 160, 90
    base = rng.integers(0, 5, (h // 10 + 1, w // 10 + 1)).repeat(10, 0).repeat(10, 1)[:h, :w] * 50
    frames = []
    for i in range(8):
        a = np.stack([base, base[::-1], base // 2 + 9], -1).astype(np.uint8)
        a[10 + i:40 + i, 5 + 4 * i:50 + 4 * i] = (200, i * 9, 30)
        if i == 4:
            frames.append(frames[-1])
            continue
        im = RI.fromarray(a)
        if kind == "P":
            im = im.quantize(16 + i % 2)
        elif kind == "L":
            im = im.convert("L")
        elif kind == "RGBA":
            im.putalpha(RI.fromarray(((a[..., 0] != 200) * 255).astype(np.uint8)))
        frames.append(im)
    out = io.BytesIO()
    frames[0].save(out, "TIFF" if kind != "RGBA" else "PNG", save_all=True, append_images=frames[1:])
    return out.getvalue()


@pytest.mark.parametrize("options", [
    {}, {"optimize": False}, {"disposal": 2}, {"disposal": 2, "transparency": 0}, {"duration": 40, "loop": 0},
    {"duration": list(range(10, 90, 10)), "disposal": [0, 1, 2, 0, 1, 2, 3, 1]}, {"transparency": 3}, {"interlace": 0},
    {"palette": bytes(range(240))},
], ids=str)
@pytest.mark.parametrize("kind", ["RGB", "P", "L", "RGBA"])
def test_animation_bytes(kind, options):
    data = frames_file(kind, 1)
    assert saved(RI, data, **options) == saved(OI, data, **options)


@pytest.mark.parametrize("path", FILES, ids=os.path.basename)
def test_fixture_frames_and_resave(path):
    data = open(path, "rb").read()
    results = []
    for I in (RI, OI):
        log = []
        try:
            im = I.open(io.BytesIO(data))
            for i in range(200):
                im.seek(i)
                log.append((im.mode, im.size, im.tobytes(), sorted((k, str(v)) for k, v in im.info.items())))
        except Exception as e:  # noqa: BLE001
            log.append(f"{type(e).__name__}: {e}")
        for options in ({}, {"save_all": True}, {"save_all": True, "disposal": 2}):
            try:
                im = I.open(io.BytesIO(data))
                out = io.BytesIO()
                im.save(out, "GIF", **options)
                log.append(out.getvalue())
            except Exception as e:  # noqa: BLE001
                log.append(f"{type(e).__name__}: {e}")
        results.append(log)
    assert results[0] == results[1]


def walk(I, source, order):
    """What a reader sees that goes to frames in this order: pixels, or the kind of error."""
    log = []
    with I.open(source) as im:
        for i in order:
            try:
                im.seek(i)
                im.load()
                log.append((im.mode, im.size, sorted(im.info), im.convert("RGBA").tobytes()))
            except Exception as e:  # noqa: BLE001
                log.append((type(e).__name__, str(e)))
    return log


@pytest.mark.parametrize("kind", ["RGB", "P", "L", "RGBA"])
def test_frames_in_any_order(kind, tmp_path):
    """Frames are decoded ahead of time from the second on, from memory and from a file."""
    data = saved(RI, frames_file(kind, 5), disposal=2)
    path = tmp_path / "a.gif"
    path.write_bytes(data)
    n = RI.open(io.BytesIO(data)).n_frames
    for order in (range(n + 1), [n - 1], [2, 1, 2, 0, 3], [1, 1, 0, n - 1]):
        want = walk(RI, io.BytesIO(data), order)
        assert walk(OI, io.BytesIO(data), order) == want
        assert walk(OI, path, order) == want


def test_damaged_frames():
    rng = random.Random(3)
    good = saved(RI, frames_file("RGB", 6))
    for _ in range(80):
        data = bytearray(good)
        if rng.random() < 0.5:
            del data[rng.randrange(len(data) // 4, len(data)):]
        for _ in range(rng.randrange(3)):
            data[rng.randrange(800, len(data))] = rng.randrange(256)
        want, got = (outcome(I, bytes(data)) for I in (RI, OI))
        assert got == want


def outcome(I, data):
    try:
        return walk(I, io.BytesIO(data), range(8))
    except Exception as e:  # noqa: BLE001
        return type(e).__name__
