"""Puts work off until someone needs the pixels, so chained steps can be combined or skipped.

Two kinds of image can wait: one that is a single colour, and one that is a table look-up over
another image's bytes. A look-up of a look-up is one look-up; so is a blend with a plain colour, or a
blend of two look-ups over the same pixels. `invert`, a tone curve and two enhancements in a row then
cost one pass over memory, which is what such simple steps spend their time on.

Crops, flips and quarter turns wait too; `view.py` has those. `plancolor.py` has chains of other colour steps.

Reading `im.buf` runs the plan (`run` below), so other code never sees the difference.
Combined tables come from the kernels that would have done the work, run once over every byte value.
The plan holds a share of its source, and a buffer with shares is copied before it is written, so
later changes to the source don't show. `TURBOIMG_PLAN=0` turns all of this off.
"""
from __future__ import annotations

import ctypes
import os
import threading

from . import storage
from .buffers import Buffer, copy
from .native import check, lib

RAMP = bytes(range(256))
_IDENTITY = RAMP * 4
_WORTH = 1 << 16 if os.environ.get("TURBOIMG_PLAN") != "0" else 1 << 62  # smaller images are done sooner than planned
_running = threading.RLock()


class Plan:
    """`tables` has 256 entries for each of the four bytes of a pixel; one-byte pixels use the first.
    `source` is the buffer to look bytes up in, or None when every entry is the same colour."""

    __slots__ = ("source", "tables")

    def __init__(self, source: Buffer | None, tables: bytes):
        if source is not None:
            source.shares += 1
        self.source, self.tables = source, tables

    def drop(self) -> None:
        if self.source is not None:
            self.source.shares -= 1
            self.source = None


class Steps:
    """Base of the chains in `plancolor`, which run under locks of their own."""

    __slots__ = ()
    tables = None


def worth(nbytes: int) -> bool:
    # Plans work colours out on images of one pixel, which would show up in the allocator's statistics.
    return nbytes >= _WORTH and not storage.watching


def solid(word: int) -> Plan:
    """Every pixel is the same four bytes (one-byte pixels: the lowest)."""
    return Plan(None, b"".join(bytes((word >> s & 255,)) * 256 for s in (0, 8, 16, 24)))


def _look(im):
    """What `im` is made of: (source or None, tables), or None if its bytes can change under us."""
    plan = im.plan
    if plan is not None and plan.tables is not None:
        return plan.source, plan.tables
    return (im.buf, _IDENTITY) if im.buf.stable else None


def look_up(im, tables: bytes, mode: str):
    """`im` through `tables` (1024 bytes) as a planned image, or None to do it now."""
    if im.nbytes < _WORTH:
        return None
    if isinstance(im.plan, Steps):
        return im.plan.look_up(im, tables, mode)
    seen = _look(im)
    if seen is None:
        return None
    source, before = seen
    if before is not _IDENTITY:
        tables = b"".join(before[i:i + 256].translate(tables[i:i + 256]) for i in (0, 256, 512, 768))
    return type(im)(mode, im.size, plan=Plan(source, tables))


def invert(im):
    return look_up(im, RAMP[::-1] * 4, im.mode)


def combine(a, b, kernel):
    """`kernel(a, b)`, for one that treats every byte alike, when both images come from one source or
    one of them is a plain colour. `kernel` gets two 256-pixel rows and a row to write, by address."""
    if a.nbytes < _WORTH or a.size != b.size or a.plan is None and b.plan is None:
        return None
    left, right = _look(a), _look(b)
    if left is None or right is None:
        return None
    source = left[0] if left[0] is not None else right[0]
    if left[0] is not None and right[0] is not None and left[0] is not right[0]:
        return None
    rows, out = [], (ctypes.c_ubyte * 1024)()
    for _, tables in (left, right):
        row = bytearray(1024)
        for i in range(4):
            row[i::4] = tables[i * 256:i * 256 + 256]
        rows.append(bytes(row))
    kernel(rows[0], rows[1], out)
    done = bytes(out)
    tables = b"".join(done[i::4] for i in range(4))
    return type(a)(a.mode, a.size, plan=Plan(source, tables))


def recolour(im, step):
    """A step that treats every pixel alike, on a plain image: do one pixel."""
    plan = im.plan
    if plan is None or plan.source is not None or storage.watching:
        return None
    one = type(im)(im.mode, (1, 1), zero=False)
    _fill(one, one.buf.ptr, _word(plan.tables))
    done = step(one)
    word = int.from_bytes(bytes(done.view()), "little")
    if done.pixelsize == 1:
        word *= 0x01010101
    elif done.pixelsize == 2:
        return None
    out = type(im)(done.mode, im.size, plan=solid(word))
    out.palette = done.palette
    return out


def _word(tables: bytes) -> int:
    return tables[0] | tables[256] << 8 | tables[512] << 16 | tables[768] << 24


def _fill(im, ptr: int, word: int) -> None:
    if im.pixelsize == 1:
        word = (word & 255) * 0x01010101
    check(lib.ti_fill(0, im.pixelsize, word, None, 0, 0, ptr, im.nbytes, im.linesize, im.xsize, im.ysize))


def run(im) -> Buffer:
    """Does the planned work and gives `im` its buffer."""
    plan = im.plan
    if isinstance(plan, Steps):
        return plan.run(im)
    with _running:
        plan = im.plan
        if plan is None:  # another thread was first
            return im.buf
        if plan.tables is None:
            return plan.run(im)
        n = im.nbytes
        buf = Buffer(n)
        source, tables = plan.source, plan.tables
        if source is None:
            _fill(im, buf.ptr, _word(tables))
        elif tables == _IDENTITY:
            copy(buf.ptr, source.ptr, n)
        else:
            wide = im.pixelsize == 4
            check(lib.ti_lut(5 if wide else 0, source.ptr, n, im.xsize * im.ysize, buf.ptr, n, tables, 1024 if wide else 256))
        im.buf = buf  # only now, since other threads take a buffer they find as done
        im.plan = None
        plan.drop()
        return buf
