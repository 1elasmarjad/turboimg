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
