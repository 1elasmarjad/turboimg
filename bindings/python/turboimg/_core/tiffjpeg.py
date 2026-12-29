"""JPEG strips and tiles inside TIFF files, through the JPEG decoder of the engine. The rules for what
a strip may look like are those of libtiff's `tif_jpeg.c`."""
from __future__ import annotations

import ctypes
import os
from concurrent.futures import ThreadPoolExecutor

from .buffers import Buffer
from .jpeg import _address, _scratch
from .native import MALFORMED, TOO_SMALL, TRUNCATED, check, lib
from .tiffdir import Broken

_AUTO, _RGB, _YCC = 0, 2, 3  # colour spaces the file may claim
_RGBX, _RAW = 2, 7  # what the decoder writes
_WIDE = {("RGB", "RGB"), ("RGB", "RGBX"), ("RGBX", "RGBX"), ("RGBX", "RGB")}
_pool = None


def _workers():
    global _pool
    if _pool is None:
        _pool = ThreadPoolExecutor(min(os.cpu_count() or 1, 16), "tiff-jpeg")
    return _pool


def frame(data: bytes):
    """Width, height, bits and sampling factors from the frame header, or None."""
    at = 2
    while at + 9 < len(data):
        if data[at] != 0xFF:  # libjpeg steps over stray bytes between segments
            at += 1
            continue
        mark = data[at + 1]
        if mark == 0xFF:
            at += 1
            continue
        if mark in (0, 1, 0xD8) or 0xD0 <= mark <= 0xD7:
            at += 2
            continue
        size = data[at + 2] << 8 | data[at + 3]
        if 0xC0 <= mark <= 0xCF and mark not in (0xC4, 0xC8, 0xCC):
            n = data[at + 9]
            parts = data[at + 10:at + 10 + 3 * n]
            if len(parts) < 3 * n:
                return None
            return (data[at + 7] << 8 | data[at + 8], data[at + 5] << 8 | data[at + 6], data[at + 4],
                    [(p >> 4, p & 15) for p in parts[1::3]])
        if mark in (0xD9, 0xDA):
            return None
        at += 2 + size
    return None


def decode_stream(src: bytes, space: int, out: int, w: int, rows: int, stride: int, ptr: int, room: int, fancy: int = 1) -> None:
    """One whole JPEG file into memory at `ptr`. Damage leaves what came before it, as libtiff does."""
    info = (ctypes.c_uint64 * 8)()
    if lib.ti_jpeg_header(src, len(src), info, 8) != 1:
        raise Broken
    status = TOO_SMALL
    for careful in (info[4] == 0, True):
        words, layers, coefs = (0, 0, info[5]) if careful else (info[4], info[7], 0)
        words += words & 1  # the 64-bit words after them must be aligned
        m = _scratch.take(words * 4 + layers * 8 + coefs * 2)
        try:
            at = _address(m)
            status = lib.ti_jpeg_decode(
                src, len(src), space, out, 1, fancy, 2, w, rows, stride,
                at, words, at + words * 4, layers, at, coefs, ptr, room)
        finally:
            _scratch.give(m)
        if status != TOO_SMALL:
            break
    if status == MALFORMED:  # libjpeg gave up before the last row, and so does libtiff
        raise Broken
    if status != TRUNCATED:
        check(status)


def whole_file(tables: bytes, strip: bytes) -> bytes:
    """The strip with the shared tables put in front, and an end marker in case it was cut short."""
    if len(tables) > 4 and strip[:2] == b"\xff\xd8":
        end = len(tables) - 2 if tables[-2:] == b"\xff\xd9" else len(tables)
        return b"".join((tables[:end], strip[2:], b"\xff\xd9"))
    return strip + b"\xff\xd9"


def decode_jpeg(codec, d, planes, ops):
    im = codec.im
    contig = d.planar == 1
    samples = d.spp if contig else 1
    ycc = contig and d.photometric == 6
    if d.bits != 8:
        raise Broken
    tables, view = d.blob(347), d.data
    px = im.pixelsize
    line, ptr = im.linesize, im.wptr()
    pair = codec.mode, codec.rawmode
    # The decoder can write the image's own layout in the usual cases. Otherwise it fills a chunk that
    # is unpacked row by row.
    if ycc or samples == 3 and pair in _WIDE:
        out, step = _RGBX, 4
        direct = pair in _WIDE
    else:
        out, step = _RAW, samples
        direct = samples == 1 and planes == 1 and pair in (("L", "L"), ("P", "P"), ("P", "L"))
    space = _YCC if ycc else _RGB if out == _RGBX else _AUTO
    if ycc and not direct and samples == 3 and codec.bits != 24:
        raise Broken
    first = [None]

    def one(job):
        plane, down, across = job
        i = (plane * d.down + down) * d.across + across
        at, n = d.offsets[i], d.counts[i]
        if not n or at + n > len(view):
            raise Broken
        src = whole_file(tables, bytes(view[at:at + n]))
        seen = frame(src)
        if seen is None:
            raise Broken
        jw, jh, bits, factors = seen
        rows = d.ch if d.tiled else min(d.ch, d.height - down * d.ch)
        last = not d.tiled and down == d.down - 1
        if jw > d.cw or jh > rows and not (last and jw == d.cw):
            raise Broken
        if len(factors) != samples or bits != 8 or any(f != (1, 1) for f in factors[1:]):
            raise Broken
        if factors[0] != (first[0] if ycc else (1, 1)):
            raise Broken
        x, y = across * d.cw, down * d.ch
        w, h = min(d.cw, d.width - x), min(rows, d.height - y)
        if direct and w == d.cw and jh <= h:
            decode_stream(src, space, out, w, h, line, ptr + y * line + x * px, (h - 1) * line + w * px)
            return
        tall = max(rows, jh)
        stride = d.cw * step
        chunk = Buffer(stride * tall, zero=True)
        decode_stream(src, space, out, d.cw, tall, stride, chunk.ptr, stride * tall)
        to = ptr + y * line + x * px
        if direct:
            for k in range(h):
                ctypes.memmove(to + k * line, chunk.ptr + k * stride, w * px)
            return
        source = chunk
        if step == 4 and samples == 3:
            source, stride = _narrow(chunk, d.cw, tall), d.cw * 3
        check(lib.ti_unpack(ops[plane], source.ptr, stride * h, stride, to, (h - 1) * line + w * px, line, w, h, 0))

    if ycc and d.says_subsampling:
        first[0] = d.subsampling
    elif ycc:
        for at, n in zip(d.offsets, d.counts):  # libtiff takes the sampling from the first strip there is
            if n and at + n <= len(view):
                seen = frame(whole_file(tables, bytes(view[at:at + n])))
                if seen and seen[3]:
                    first[0] = seen[3][0]
                break
    jobs = [(p, y, x) for p in range(planes) for y in range(d.down) for x in range(d.across)]
    if planes == 1 and len(jobs) > 2:
        list(_workers().map(one, jobs))
    else:  # planes share pixels, so they take turns
        for job in jobs:
            one(job)
    if planes > 3 and im.mode == "RGBA" and d.extra and d.extra[0] in (0, 1):
        from .raw import find_unpacker

        op, _ = find_unpacker("RGBA", "RGBa")
        n = line * im.ysize
        copy = Buffer(n)
        ctypes.memmove(copy.ptr, ptr, n)
        check(lib.ti_unpack(op, copy.ptr, n, line, ptr, n, line, im.xsize, im.ysize, 0))


def _narrow(chunk, w, rows):
    """RGBX to RGB, for the rare raw mode the decoder can't write itself."""
    out = Buffer(w * 3 * rows)
    a = (ctypes.c_char * (w * rows * 4)).from_address(chunk.ptr)
    b = memoryview((ctypes.c_char * (w * rows * 3)).from_address(out.ptr)).cast("B")
    for i in range(3):
        b[i::3] = memoryview(a).cast("B")[i::4]
    return out


def undo_ojpeg(d, view):
    """Old-style JPEG, for files that hold one whole JPEG stream. Returns full-size YCbCr samples: libtiff
    repeats the chroma and does its own colour conversion."""
    at = d.values(513, 1)
    at = at[0] if at else d.offsets[0]
    if view[at:at + 2] != b"\xff\xd8":
        raise Broken
    src = bytes(view[at:]) + b"\xff\xd9"
    seen = frame(src)
    if seen is None or seen[:3] != (d.width, d.height, 8) or len(seen[3]) != 3:
        raise Broken
    stride = d.width * 3
    out = Buffer(stride * d.height, zero=True)
    decode_stream(src, _AUTO, _RAW, d.width, d.height, stride, out.ptr, stride * d.height, fancy=0)
    return (ctypes.c_char * out.nbytes).from_address(out.ptr), out
