"""Plans for colour steps: conversions, matrices, tables, single bands and joined bands.

`plan` can merge steps that are all table look-ups. The steps here differ, so a `Chain` keeps a list of
them, and the engine runs the list over one small block of pixels after another (`ti_pipeline`). That uses
the kernels each step would have used alone, so the bytes are the same; what goes is the trips to memory
between steps.

Putting work off can also cost: work is done twice when two results build on one image nobody has read,
and a small result can keep a large source alive. So only the first result builds on a waiting image, the
second runs it. And sources held by smaller results may add up to `_HOLD` bytes; past that, steps run at once.
"""
from __future__ import annotations

import ctypes
import threading
import weakref

from . import plan as planner
from .buffers import Buffer
from .native import check, lib

CONVERT, LUT, BAND, SHUFFLE, MATRIX = range(5)
_BYTES, _BANDS = 0, 5  # kinds of table, from core/ops/color_lut.blood
_HEAVY = range(8, 13)  # YCbCr and HSV cost far more than a trip to memory
_HOLD = 64 << 20
_WORTH = 1 << 20  # smaller images stay in the cache between steps, so there is no trip to save
_held: dict[int, int] = {}  # what each waiting chain keeps alive beyond the size of its result


class Chain(planner.Steps):
    """`steps` are (kind, op, table) over the pixels of `source`. `siblings` are the other bands of a split."""

    __slots__ = ("source", "steps", "siblings", "lock", "used")

    def __init__(self, source: Buffer, steps: tuple, extra: int, siblings=None):
        source.shares += 1
        self.source, self.steps, self.siblings, self.used = source, steps, siblings, False
        self.lock = siblings.lock if siblings else threading.Lock()
        if extra > 0:
            _held[id(self)] = extra

    def drop(self) -> None:
        source, self.source = self.source, None
        if source is not None:
            source.shares -= 1
            _held.pop(id(self), None)

    def run(self, im) -> Buffer:
        with self.lock:
            if im.plan is not self:  # another thread was first
                return im.buf
            if self.siblings is not None and self.siblings.run(im):
                return im.buf
            buf = Buffer(im.nbytes)
            run_steps(self.source, self.steps, im.xsize * im.ysize, buf)
            im.buf = buf  # only now, since other threads take a buffer they find as done
            im.plan = None
            self.drop()
            return buf

    def look_up(self, im, tables: bytes, mode: str):
        step = (LUT, _BYTES, tables[:256]) if im.pixelsize == 1 else (LUT, _BANDS, tables)
        seen = _made_of(im)
        if seen is None:
            return None
        source, steps = seen
        return _wait(im, mode, source, _join(steps, step))


class _Siblings:
    """The bands of one split. When one is read and others still wait, one pass makes them all."""

    __slots__ = ("images", "lock")

    def __init__(self):
        self.images, self.lock = [], threading.Lock()

    def run(self, wanted) -> bool:
        """Makes `wanted` and all others that wait, unless `wanted` is the only one."""
        waiting = [(i, im) for i, im in enumerate(r() for r in self.images) if im is not None and im.plan is not None]
        if len(waiting) < 2 or all(im is not wanted for _, im in waiting):
            return False
        source = waiting[0][1].plan.source
        n, bands = source.nbytes // 4, len(self.images)
        gap = n + 63 & -64
        planes = Buffer(gap * bands)
        picks = 0x300 if bands == 2 else 0x03020100 & (1 << 8 * bands) - 1
        check(lib.ti_split(source.ptr, source.nbytes, n, bands, gap, picks, planes.ptr, planes.nbytes))
        for i, im in waiting:
            plan = im.plan
            im.buf = planes.part(i * gap, n)
            im.plan = None
            plan.drop()
        return True


def run_steps(source: Buffer, steps: tuple, n: int, out: Buffer) -> None:
    words, tables, at = [], [], 0
    for kind, op, table in steps:
        words += kind, op, at
        if table is not None:
            tables.append(table)
            at += len(table)
    check(lib.ti_pipeline(source.ptr, source.nbytes, n, (ctypes.c_uint32 * len(words))(*words), len(words),
                          b"".join(tables), at, out.ptr, out.nbytes))


def _join(steps: tuple, step: tuple) -> tuple:
    """Adds a step, or folds it into the last one."""
    if steps:
        kind, op, table = steps[-1]
        if kind == step[0] == LUT and op == step[1]:
            after = step[2]
            merged = b"".join(table[i:i + 256].translate(after[i:i + 256]) for i in range(0, len(table), 256))
            return (*steps[:-1], (LUT, op, merged))
    return (*steps, step)


def _made_of(im):
    """(source, steps) to build on, or None if that can't wait."""
    plan = im.plan
    if plan is None or plan.tables is None:
        source = plan.source if isinstance(plan, Chain) else None
        if source is not None and not plan.used and len(plan.steps) <= 12:
            plan.used = True
            return source, plan.steps
        return (im.buf, ()) if im.buf.stable else None
    source = plan.source  # read once: another thread may be running the plan
    if source is None:
        return None
    return source, ((LUT, _BYTES, plan.tables[:256]) if im.pixelsize == 1 else (LUT, _BANDS, plan.tables),)


def _worth(im) -> bool:
    return im.nbytes >= _WORTH and planner.worth(im.nbytes)


def _later(im, mode: str, *more, siblings=None):
    """`im` after the steps `more`, as a planned image, or None to do it now."""
    if not _worth(im):
        return None
    seen = _made_of(im)
    if seen is None:
        return None
    source, steps = seen
    for step in more:
        steps = _join(steps, step)
    return _wait(im, mode, source, steps, siblings)


def _wait(im, mode: str, source: Buffer, steps: tuple, siblings=None):
    out = type(im)(mode, im.size, plan=_NOT_YET)
    extra = source.nbytes - out.nbytes
    out.plan = Chain(source, steps, extra, siblings)
    if siblings is None and extra > 0:
        _settle(out)
    return out


def _settle(im) -> None:
    """Runs a new image at once when waiting ones hold too much already."""
    if sum(list(_held.values())) > _HOLD:
        im.force()


class _NotYet:
    """Stands in while an image that tells us its size is being made."""

    tables = source = None

    def drop(self) -> None:
        pass


_NOT_YET = _NotYet()


def convert(im, op: int, mode: str):
    if op in _HEAVY:
        if im.plan is None:
            return None
        out = _later(im, mode, (CONVERT, op, None))
        if out is not None:
            out.force()
        return out
    return _later(im, mode, (CONVERT, op, None))


def matrix(im, mode: str, numbers: bytes):
    return _later(im, mode, (MATRIX, mode == "L", numbers))


def band(im, byte: int):
    """One band of a four-byte image. Reading several bands of an image that waits should run it once."""
    if im.plan is not None and im.plan.tables is None:
        im.force()
    return _later(im, "L", (BAND, byte, None))


def split(im):
    if not _worth(im):
        return None
    im.force()
    if not im.buf.stable:
        return None
    family = _Siblings()
    out = []
    for i in range(im.bands):
        one = _later(im, "L", (BAND, 3 if im.bands == 2 and i else i, None), siblings=family)
        family.images.append(weakref.ref(one))
        out.append(one)
    for one in out:
        _settle(one)
    return tuple(out)


def merge(first, mode: str, bands):
    """Bands that all come from one image, maybe through tables, make one shuffle and one look-up."""
    source, picks, tables, plain = None, [], [], True
    for im in bands:
        plan = im.plan
        if plan is None or im.pixelsize != 1:
            return None
        if plan.tables is not None:
            if plan.source is not None:
                return None
            picks.append(0)  # any byte does: the table gives one colour
            tables.append(plan.tables[:256])
            plain = False
            continue
        if not isinstance(plan, Chain):
            return None
        steps = plan.steps
        if steps[0][0] != BAND or len(steps) > 2 or (len(steps) == 2 and steps[1][0] != LUT):
            return None
        held = plan.source  # None if another thread has just run it
        if held is None or source is not None and held is not source:
            return None
        source = held
        picks.append(steps[0][1])
        tables.append(steps[1][2] if len(steps) == 2 else planner.RAMP)
        plain = plain and len(steps) == 1
    if source is None:
        return None
    if len(bands) == 2:
        picks, tables = [picks[0], 128, 128, picks[1]], [tables[0], _ZERO, _ZERO, tables[1]]
    elif len(bands) == 3:
        picks.append(128)
        tables.append(_ZERO)
    steps = ((SHUFFLE, sum(p << 8 * i for i, p in enumerate(picks)), None),)
    if not plain:
        steps = (*steps, (LUT, _BANDS, b"".join(tables)))
    return type(first)(mode, first.size, plan=Chain(source, steps, 0))


_ZERO = bytes(256)
