"""resize, reduce, transpose, transform. Argument checks follow `_imaging.c`, in its order."""
from __future__ import annotations

from array import array
from ctypes import c_float
from operator import index
from struct import Struct

from . import storage, view
from .buffers import Buffer
from .image import FLOAT32, I16, INT32, ImagingCore, by_connector
from .native import check, lib
from .view import window

_floats = Struct("<4f")
_pair = Struct("<2f")
_map = Struct("<4d").pack
_INT_MAX = 2**31 - 1
_NEAREST = 0
# filter -> how far it reaches, for Pillow's own size limit
_REACH = {4: 0.5, 2: 1.0, 5: 1.0, 3: 2.0, 1: 3.0, 6: 2.5, 7: 4.5}
# Tests set this to 256, which keeps the engine to the kernels every CPU can run
_PLAIN = 0
_KINDS = {INT32: 3, FLOAT32: 4}
# Which channels a kernel writes, by number of bands. The others come out as zero.
_KEEP = {1: 0xFFFFFFFF, 2: 0xFF0000FF, 3: 0x00FFFFFF, 4: 0xFFFFFFFF}


def _kind(im) -> int:
    """How the engine should read the pixels: bytes, 16-bit, big-endian 16-bit, int32 or float32."""
    if im.type == I16:
        return 2 if im.mode == "I;16N" else 1
    return _KINDS.get(im.type, 0)


def _cropped(im, box):
    return im.copy() if box == (0, 0, im.xsize, im.ysize) else im.crop(box)


def _passes(im, xsize, ysize, x0, y0, x1, y1) -> int:
    return (xsize != im.xsize or x0 != 0 or x1 != xsize) + (ysize != im.ysize or y0 != 0 or y1 != ysize)


def _too_big(lo: float, hi: float, out: int, reach: float) -> bool:
    """Whether Pillow would refuse to allocate the weights."""
    support = reach * max((hi - lo) / out, 1.0)
    return out > _INT_MAX // ((-int(-support // 1)) * 2 + 1) // 8


def _items(v, n: int, position: int):
    """`v` if it is a sequence of `n` items, or the TypeError of Pillow's argument parser."""
    if isinstance(v, tuple):
        kind = "tuple"
    elif isinstance(v, (str, bytes)) or not hasattr(v, "__getitem__") or not hasattr(v, "__len__"):
        name = "None" if v is None else type(v).__name__
        raise TypeError(f"argument {position} must be {n}-item tuple, not {name}")
    else:
        kind = "sequence"
    if len(v) != n:
        raise TypeError(f"argument {position} must be {kind} of length {n}, not {len(v)}")
    return v


def _box(box) -> tuple[float, ...]:
    """The box as C floats."""
    try:
        return _floats.unpack(_floats.pack(*box))
    except Exception:  # noqa: BLE001  the slow way finds the right words, or an answer after all
        pass
    values = array("d", list(_items(box, 4, 3)))
    try:
        return _floats.unpack(_floats.pack(*values))
    except OverflowError:
        return tuple(c_float(v).value for v in values)


def resize(self, size, resample=_NEAREST, box=None):
    xsize, ysize = size if type(size) is tuple and len(size) == 2 else _items(size, 2, 1)
    xsize, ysize = index(xsize), index(ysize)
    x0, y0, x1, y1 = (0.0, 0.0, float(self.xsize), float(self.ysize)) if box is None else _box(box)
    resample = index(resample)
    if xsize < 1 or ysize < 1:
        raise ValueError("height and width must be > 0")
    if x0 < 0 or y0 < 0:
        raise ValueError("box offset can't be negative")
    if x1 > self.xsize or y1 > self.ysize:
        raise ValueError("box can't exceed original image size")
    w, h = x1 - x0, y1 - y0
    if w < 0 or h < 0:
        raise ValueError("box can't be empty")
    if box is not None:
        # C subtracts floats. The last bits decide which pixel a position on the edge of two falls on.
        w, h = _pair.unpack(_pair.pack(w, h))
    if w == xsize and h == ysize and x0 == int(x0) and y0 == int(y0):
        return _cropped(self, (int(x0), int(y0), int(x1), int(y1)))
    if resample == _NEAREST:
        out = self.like(size=(xsize, ysize))
        if self.palette is not None:
            out.palette = self.palette.copy()
        ptr, n, line, _lease = window(self)
        check(lib.ti_nearest(ptr, n, self.xsize, self.ysize, self.pixelsize, line,
                             _map(w / xsize, x0, h / ysize, y0), 32, out.buf.ptr, out.nbytes, xsize, ysize))
        return out
    if self.mode in ("P", "1"):
        raise ValueError("image has wrong mode")
    reach = _REACH.get(resample)
    if reach is None:
        raise ValueError("unsupported resampling filter")
    # Below this sum no filter comes near the limit.
    if xsize + ysize + self.xsize + self.ysize > 10_000_000 and (
            _too_big(x0, x1, xsize, reach) or _too_big(y0, y1, ysize, reach)):
        raise MemoryError
    if not self.xsize or not self.ysize:
        return ImagingCore(self.mode, (xsize, ysize))
    if storage.watching and _passes(self, xsize, ysize, x0, y0, x1, y1) == 2:
        self.like(size=(xsize, self.ysize))  # callers who count images expect one between the passes
    out = self.like(size=(xsize, ysize))
    # Only strong downscales of large images use the scratch rows.
    room = out.linesize * self.ysize if ysize * 2 < self.ysize and self.ysize > 64 else 0
    scratch = Buffer(room) if room else None
    ptr, n, line, _lease = window(self)
    check(lib.ti_resample(
        ptr, n, self.xsize, self.ysize, self.pixelsize, line, _kind(self), _KEEP[self.bands], resample + _PLAIN,
        _floats.pack(x0, y0, x1, y1), 16, scratch.ptr if room else 0, room, out.buf.ptr, out.nbytes, xsize, ysize))
    return out


def reduce(self, factor, box=None):
    xs, ys = map(index, _items(factor, 2, 1))
    x0, y0, x1, y1 = (0, 0, *self.size) if box is None else map(index, _items(box, 4, 2))
    if xs < 1 or ys < 1:
        raise ValueError("scale must be > 0")
    if x0 < 0 or y0 < 0:
        raise ValueError("box offset can't be negative")
    if x1 > self.xsize or y1 > self.ysize:
        raise ValueError("box can't exceed original image size")
    if x1 <= x0 or y1 <= y0:
        raise ValueError("box can't be empty")
    if xs == 1 and ys == 1:
        return _cropped(self, (x0, y0, x1, y1))
    if self.mode in ("P", "1") or self.type == I16:
        raise ValueError("image has wrong mode")
    w, h = x1 - x0, y1 - y0
    out = self.like(size=((w - 1) // xs + 1, (h - 1) // ys + 1))
    ptr, n, wide, high, left, top, _lease = view.placed(self)
    check(lib.ti_reduce(
        ptr, n, wide, high, self.pixelsize, _kind(self), _KEEP[self.bands],
        xs, ys, left + x0, top + y0, w, h, out.buf.ptr, out.nbytes))
    return out


def transpose(self, op):
    op = index(op)
    if not 0 <= op <= 6:
        raise ValueError("No such transpose operation")
    later = view.transpose(self, op)
    if later is not None:
        return later
    out = self.like(size=self.size if op in (0, 1, 3) else self.size[::-1])
    if self.palette is not None:
        out.palette = self.palette.copy()
    check(lib.ti_transpose(self.buf.ptr, self.nbytes, self.xsize, self.ysize, self.pixelsize,
                           self.linesize, op, out.buf.ptr, out.nbytes))
    return out


_ENTRIES = {0: 6, 2: 8, 3: 8}  # affine, perspective, quad


def transform(self, box, im, method, data, filter=_NEAREST, fill=1):
    """Fills `box` of this image from `im`."""
    x0, y0, x1, y1 = map(index, _items(box, 4, 1))
    if not isinstance(im, type(self)):
        raise TypeError(f"argument 2 must be ImagingCore, not {type(im).__name__}")
    method, filter, fill = index(method), index(filter), index(fill)
    try:
        n = len(data)
    except TypeError:
        raise TypeError("argument must be a sequence") from None
    if n != _ENTRIES.get(method):
        raise ValueError("wrong number of matrix entries")
    a = array("d", list(data))
    if im.mode != self.mode:
        raise ValueError("image has wrong mode")
    if filter not in (0, 2, 3):
        raise ValueError("bad filter number")
    if im.palette is not None:
        self.palette = im.palette.copy()
    x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, self.xsize), min(y1, self.ysize)
    if x1 <= x0 or y1 <= y0:
        return
    if im is self:
        im = im.copy()
    out = self.wptr()
    a.extend([0.0] * (8 - n))
    # Covering the whole image with `fill` set leaves none of the old pixels.
    fresh = bool(fill) and x0 == y0 == 0 and (x1, y1) == self.size
    check(lib.ti_transform(
        im.buf.ptr, im.nbytes, im.xsize, im.ysize, im.pixelsize, _kind(im), _KEEP[im.bands], method, filter, bool(fill), fresh,
        a.tobytes(), 64, out, self.nbytes, self.xsize, self.ysize, x0, y0, x1, y1))


def install(cls, module) -> None:
    cls.resize = resize
    cls.reduce = reduce
    cls.transpose = transpose
    cls.transform = transform
    by_connector("resize")
