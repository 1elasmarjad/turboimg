"""The GIF writer's inner work: what changed between frames, and compressing frames in parallel.

`GifImagePlugin` decides what to write; these helpers do it over the engine. They only take frames of
one byte a pixel and answer `None` for anything else, which sends the caller down Pillow's own route.
"""
from __future__ import annotations

import ctypes
import os
from collections import deque

from .buffers import Buffer
from .image import ImagingCore
from .native import check, lib

_WINDOW = 64 << 20  # pixels held back before they are compressed
_ramp = bytes(range(256))


def _colours(frame):
    """The RGBA value `frame.convert("RGBA")` gives each of the 256 pixel values."""
    palette, table = frame.palette, frame.im.palette
    key = frame.mode, frame.im.mode, repr(frame.info.get("transparency")), palette and (
        palette.mode, palette.rawmode, palette.dirty, bytes(palette.palette)), table and (table.mode, bytes(table.data))
    for known, colours in _known:
        if known == key:
            return colours
    core = ImagingCore(frame.im.mode, (256, 1), zero=False)
    ctypes.memmove(core.buf.ptr, _ramp, 256)
    if table is not None:
        core.palette = table.copy()
    ramp = frame._new(core)
    if ramp.palette is not None and palette is not None:
        ramp.palette.dirty = palette.dirty
    colours = (ctypes.c_uint32 * 256).from_buffer_copy(ramp.convert("RGBA").tobytes())
    _known.append((key, colours))
    return colours


# The last two answers: a frame is compared with the one before it and then with the one after.
_known: deque = deque(maxlen=2)


def values_used(im):
    """The pixel values an `L` or `P` image has, in order."""
    seen = ctypes.create_string_buffer(256)
    check(lib.ti_values_used(im.buf.ptr, im.nbytes, 256, seen, 256))
    return [v for v, some in enumerate(seen.raw) if some]


class Delta:
    """Where two frames of the same size differ."""

    def __init__(self, before, after, same_palette):
        self.before, self.after = before.im, after.im
        self.luts = (None, 0, None, 0) if same_palette else (_colours(before), 256, _colours(after), 256)
        im = self.after
        box = (ctypes.c_uint32 * 4)()
        a = self.luts
        check(lib.ti_frame_box(
            self.before.buf.ptr, im.nbytes, im.buf.ptr, im.nbytes, im.xsize, im.ysize, a[0], a[1], a[2], a[3], box, 4))
        self.box = tuple(box) if box[2] else None


def delta(before, after, same_palette):
    a, b = before.im, after.im
    if a.mode != b.mode or a.mode not in ("L", "P") or a.size != b.size or not b.nbytes:
        return None
    return Delta(before, after, same_palette)


class Batch:
    """Collects packed frames and compresses them many at a time."""

    def __init__(self, maxblock):
        self.maxblock = maxblock
        self.jobs, self.held, self.results = [], 0, []
        self.pixels = None  # of all jobs, one after the other

    def add(self, im, box, changes=None, clear=-1):
        """Queues a box of `im`. With `clear`, pixels equal to the frame before turn into that index.
        Returns the frame's number, for `data`."""
        x0, y0, x1, y1 = box
        w, h = x1 - x0, y1 - y0
        at, n = self.held, w * h
        if self.pixels is None or at + n > self.pixels.nbytes:
            # Room for a few more like this one, so that a long animation is seldom copied.
            old, self.pixels = self.pixels, Buffer(max(at * 4, at + n))
            if at:
                ctypes.memmove(self.pixels.ptr, old.ptr, at)
        a = changes.luts if changes else (None, 0, None, 0)
        before = changes.before.buf.ptr if changes else None
        check(lib.ti_frame_pack(
            before, im.nbytes if before else 0, im.buf.ptr, im.nbytes, im.xsize, x0, y0, x1, y1,
            a[0], a[1], a[2], a[3], clear, self.pixels.ptr + at, n))
        self.jobs.append((at, w, h, max(self.maxblock, w * 4)))
        self.held += n
        if self.held > _WINDOW:
            self.flush()
        return len(self.results) + len(self.jobs) - 1

    def flush(self):
        jobs, total, src = self.jobs, self.held, self.pixels
        self.jobs, self.held, self.pixels = [], 0, None
        if not jobs:
            return
        n = len(jobs)
        words = (ctypes.c_uint64 * (n * 4))(*(v for job in jobs for v in job))
        bound = sum(w * h * 2 + w * h // 64 + 256 for _, w, h, _ in jobs)
        out, ends = Buffer(bound), (ctypes.c_uint64 * n)()
        check(lib.ti_gif_encode_batch(src.ptr, total, words, n * 4, out.ptr, bound, ends, n))
        start = 0
        for end in ends:
            self.results.append(ctypes.string_at(out.ptr + start, end - start))
            start = end

    def data(self, number):
        if number >= len(self.results):
            self.flush()
        return self.results[number]


def map_frames(fn, frames):
    """`[fn(f) for f in frames]`, on threads when there is enough to do. The engine drops the GIL."""
    if len(frames) < 2 or sum(f.width * f.height for f in frames) < 1 << 17:
        return [fn(f) for f in frames]
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(min(len(frames), os.cpu_count() or 1)) as pool:
        return list(pool.map(fn, frames))


def draw(canvas, frame, box, clear, pixels=None):
    """Paints the box of an `L` or `P` frame onto an RGB or RGBA canvas, in place. False when the two
    don't fit that description. `pixels` is the address of the box's own pixels, if they aren't in `frame`."""
    if canvas.pixelsize != 4 or canvas.mode not in ("RGB", "RGBA") or frame.mode not in ("L", "P"):
        return False
    if canvas.size != frame.size or (clear is not None and not 0 <= clear < 256):
        return False
    if frame.palette is not None:
        lut = (ctypes.c_uint32 * 256).from_buffer_copy(frame.palette.data)
    else:
        lut = _GREY
    x0, y0, x1, y1 = box
    w, h = frame.size
    line = w if pixels is None else x1 - x0
    if not 0 <= x0 < x1 <= w or not 0 <= y0 < y1 <= h:
        return False
    if pixels is None:
        pixels = frame.buf.ptr + y0 * w + x0
    check(lib.ti_frame_draw(
        pixels, line * (y1 - y0 - 1) + x1 - x0, line, w, h, x0, y0, x1, y1, lut, 256,
        256 if clear is None else clear, canvas.wptr(), canvas.nbytes))
    return True


_GREY = (ctypes.c_uint32 * 256)(*(i * 0x10101 | 0xFF000000 for i in range(256)))


def skip_blocks(fp):
    """Moves `fp` past the sub-blocks it is at, as reading them one by one would."""
    start, size = fp.tell(), 1 << 12
    held = b""
    while True:
        more = fp.read(size)
        held += more
        n = lib.ti_gif_skip(held, len(held))
        if n >= 0:
            fp.seek(start + n)
            return
        if len(more) < size:
            return  # the file ends first; so does reading block by block
        start, held = start - 1 - n, held[-1 - n:]
        size = min(size * 4, 1 << 20)
