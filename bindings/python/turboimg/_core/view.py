"""Crops, flips and quarter turns that wait, like the plans of `plan.py`.

All of them are one picture: a rectangle of another image's pixels, perhaps turned. A crop of a turn, a
turn of a crop or two turns in a row are again just that, so a chain costs one pass over the pixels
that are left at its end. Resizing a crop reads the rectangle where it is and never copies it.

Small results are made at once, and so are small parts of large images, which would otherwise keep the
whole image alive.
"""
from __future__ import annotations

from weakref import ref

from . import plan as planner
from .buffers import Buffer, Lease
from .native import check, lib

# Pillow's transpose operations as (swap, right, down): read the source by columns, from the right, from the bottom.
_OPS = ((False, True, False), (False, False, True), (True, True, False), (False, True, True),
        (True, False, True), (True, False, False), (True, True, True))
_NUMBER = {op: i for i, op in enumerate(_OPS)}
_AS_IS = (False, False, False)


class View:
    """The `w` by `h` rectangle at `(x, y)` of an image with rows of `line` bytes, turned by `op`."""

    __slots__ = ("source", "line", "x", "y", "w", "h", "op")
    tables = None  # tells this from a table look-up

    def __init__(self, source: Buffer, line: int, x: int, y: int, w: int, h: int, op=_AS_IS):
        source.shares += 1
        self.source, self.line, self.x, self.y, self.w, self.h, self.op = source, line, x, y, w, h, op

    def drop(self) -> None:
        if self.source is not None:
            self.source.shares -= 1
            self.source = None

    def run(self, im) -> Buffer:
        """Gives `im` its pixels."""
        source, line, n, row = self.source, self.line, im.nbytes, self.w * im.pixelsize
        at = self.y * line + self.x * im.pixelsize
        if self.op == _AS_IS and row == line:  # nothing to do but look at the right rows
            buf = source.part(at, n) if n != source.nbytes else source
            buf.shares += buf is source
        else:
            buf = Buffer(n)
            size = (self.h - 1) * line + row
            if self.op == _AS_IS:
                check(lib.ti_paste(0, im.pixelsize, source.ptr + at, size, line, None, 0, 0, buf.ptr, n, row, self.w, self.h))
            else:
                check(lib.ti_transpose(source.ptr + at, size, self.w, self.h, im.pixelsize, line, _NUMBER[self.op], buf.ptr, n))
        im.buf, im.plan = buf, None
        self.drop()
        return buf


def _of(im):
    """(buffer, line, x, y, w, h, op) of `im`, or None if its bytes can change under us."""
    plan = im.plan
    if type(plan) is View and plan.source is not None:
        return plan.source, plan.line, plan.x, plan.y, plan.w, plan.h, plan.op
    return (im.buf, im.linesize, 0, 0, im.xsize, im.ysize, _AS_IS) if im.buf.stable else None


def _planned(im, size, view: View):
    out = type(im)(im.mode, size, plan=view)
    out.palette = None if im.palette is None else im.palette.copy()
    source = view.source
    if out.nbytes * 4 < source.nbytes or not planner.worth(out.nbytes):
        out.force()
        return out
    waiting = source.waiting
    if waiting is None:
        source.waiting = [ref(out)]
    else:
        if len(waiting) > 8:
            waiting[:] = [r for r in waiting if _waits(r(), source)]
        waiting.append(ref(out))
    return out


def crop(im, x0: int, y0: int, w: int, h: int):
    """A part that lies wholly inside `im`, or None to copy it now."""
    if type(im.plan) is not View and (not planner.worth(w * h * im.pixelsize) or w * h * 4 < im.xsize * im.ysize):
        return None
    old = _of(im)
    if old is None:
        return None
    source, line, left, top, old_w, old_h, op = old
    swap, right, down = op
    x, y, wide, high = (y0, x0, h, w) if swap else (x0, y0, w, h)
    if right:
        x = old_w - x - wide
    if down:
        y = old_h - y - high
    return _planned(im, (w, h), View(source, line, left + x, top + y, wide, high, op))


def transpose(im, number: int):
    """`im` after one of Pillow's transpose operations, or None to do it now."""
    if type(im.plan) is not View and not planner.worth(im.nbytes):
        return None
    old = _of(im)
    if old is None:
        return None
    *place, op = old
    swap, right, down = _OPS[number]
    size = (im.ysize, im.xsize) if swap else im.size
    if op[0]:  # the new step's columns are rows of the source
        right, down = down, right
    op = (op[0] != swap, op[1] != right, op[2] != down)
    return _planned(im, size, View(*place, op))


def window(im) -> tuple[int, int, int, object]:
    """(address, bytes, bytes from row to row, lease) to read `im` by. A crop is read where it lies.
    Hold on to the lease meanwhile: it keeps other threads from writing there."""
    plan = im.plan
    if type(plan) is View and plan.op == _AS_IS:
        source, line, px = plan.source, plan.line, im.pixelsize
        if source is not None:  # else another thread has just made the pixels
            return source.ptr + plan.y * line + plan.x * px, (plan.h - 1) * line + plan.w * px, line, Lease(source)
    return im.buf.ptr, im.nbytes, im.linesize, None


def placed(im):
    """(address, bytes, width, height, x, y, lease): the image that `im` lies in, and where."""
    plan = im.plan
    if type(plan) is View and plan.op == _AS_IS:
        source, line = plan.source, plan.line
        if source is not None:
            return source.ptr, source.nbytes, line // im.pixelsize, source.nbytes // line, plan.x, plan.y, Lease(source)
    return im.buf.ptr, im.nbytes, im.xsize, im.ysize, 0, 0, None


def _waits(im, source: Buffer) -> bool:
    return im is not None and type(im.plan) is View and im.plan.source is source


def settle(source: Buffer) -> None:
    """Called before a write to a shared buffer. If only views share it, making them costs less than
    copying all of it."""
    waiting, source.waiting = source.waiting, None
    if waiting is None:
        return
    images = [im for im in (r() for r in waiting) if _waits(im, source)]
    if len(images) == source.shares - 1 and sum(im.nbytes for im in images) <= source.nbytes:
        for im in images:
            im.force()
    elif images:
        source.waiting = [ref(im) for im in images]
