"""getbbox, getcolors, getextrema, getprojection, histogram, entropy, chops, blend, alpha_composite,
effects, gradients."""
from __future__ import annotations

import ctypes
import functools
import gc
import itertools
import math
import operator
import struct
from array import array
from ctypes import byref, c_double, c_float, c_int32, c_uint8, c_uint32, c_uint64

from . import plan as planner
from .buffers import Buffer
from .image import FLOAT32, I16, INT32, UINT8, ImagingCore, by_connector
from .native import check, connector, lib


# -- argument parsing the way `PyArg_ParseTuple` does it ---------------------------------------
def _image(x, n: int) -> ImagingCore:
    if not isinstance(x, ImagingCore):
        raise TypeError(f"argument {n} must be ImagingCore, not {type(x).__name__}")
    return x


def _int(x) -> int:
    v = operator.index(x)
    if not -(2**31) <= v < 2**31:
        raise OverflowError(f"signed integer is {'greater than maximum' if v > 0 else 'less than minimum'}")
    return v


def _wrong_mode() -> ValueError:
    return ValueError("image has wrong mode")


def _mismatch() -> ValueError:
    return ValueError("images do not match")


# -- chops -------------------------------------------------------------------------------------
def chop_invert(self):
    out = planner.invert(self)
    if out is not None:
        return out
    out = self.like()
    n = self.nbytes
    check(lib.ti_invert(self.buf.ptr, n, self.linesize, self.ysize, out.buf.ptr, n))
    return out


def _chop(a, b, op, scale=1.0, offset=0, bilevel=False):
    _image(b, 1)
    if a.type != UINT8 or (bilevel and (a.mode != "1" or b.mode != "1")):
        raise _wrong_mode()
    if a.type != b.type or a.bands != b.bands:
        raise _mismatch()
    if a.size == b.size:
        if not bilevel:
            out = planner.combine(a, b, lambda x, y, z: check(lib.ti_chop(op, scale, offset, x, 1024, 1024, y, 1024, 1024, 1024, 1, z, 1024)))
            if out is not None:
                return out
        out = a.like()
    else:
        out = a.like(size=(min(a.xsize, b.xsize), min(a.ysize, b.ysize)))
    check(lib.ti_chop(op, scale, offset, a.buf.ptr, a.nbytes, a.linesize, b.buf.ptr, b.nbytes, b.linesize,
                      out.linesize, out.ysize, out.buf.ptr, out.nbytes))
    return out


def screen_glow(self, blurred, gain: int):
    """`blurred`, scaled by `gain` / 256, screened over this image. Not in Pillow; see `effects.py`."""
    return _chop(self, blurred, 15, offset=gain)


def _binary_chop(name, op, bilevel=False):
    def chop(self, im):
        return _chop(self, im, op, bilevel=bilevel)

    chop.__name__ = chop.__qualname__ = "chop_" + name
    return chop


def chop_add(self, im, scale=1.0, offset=0):
    _image(im, 1)
    return _chop(self, im, 5, c_float(scale).value, _int(offset))


def chop_subtract(self, im, scale=1.0, offset=0):
    _image(im, 1)
    return _chop(self, im, 6, c_float(scale).value, _int(offset))


# The numbers are the `CHOP_*` constants in core/ops/chops.blood.
_CHOPS = {
    "lighter": 0, "darker": 1, "difference": 2, "multiply": 3, "screen": 4, "add_modulo": 10,
    "subtract_modulo": 11, "soft_light": 12, "hard_light": 13, "overlay": 14,
}


# -- blending ----------------------------------------------------------------------------------
def blend(im1, im2, alpha=0.5):
    _image(im1, 1), _image(im2, 2)
    alpha = c_float(alpha).value
    if im1.type != UINT8 or im1.palette is not None or im1.mode == "1" or im2.palette is not None or im2.mode == "1":
        raise _wrong_mode()
    if im1.type != im2.type or im1.bands != im2.bands or im1.size != im2.size:
        raise _mismatch()
    if im1 is im2 or alpha == 0.0:
        return im1.copy()
    if alpha == 1.0:
        return im2.copy()
    out = planner.combine(im1, im2, lambda x, y, z: check(lib.ti_blend(x, 1024, y, 1024, alpha, 1024, 1, z, 1024)))
    if out is not None:
        return out
    out, n = im1.like(), im1.nbytes
    check(lib.ti_blend(im1.buf.ptr, n, im2.buf.ptr, n, alpha, im1.linesize, im1.ysize, out.buf.ptr, n))
    return out


def alpha_composite(im1, im2):
    _image(im1, 1), _image(im2, 2)
    if im1.mode not in ("RGBA", "LA"):
        raise _wrong_mode()
    if im1.mode != im2.mode or im1.size != im2.size:
        raise _mismatch()
    out, n = im1.like(), im1.nbytes
    check(lib.ti_alpha_composite(im1.buf.ptr, n, im2.buf.ptr, n, im1.linesize, im1.ysize, out.buf.ptr, n))
    return out


# -- histogram ---------------------------------------------------------------------------------
_NO_COUNTS = array("I", bytes(4096))


def _range(im, extrema):
    """`(imin, fmin, scale)` for a 32-bit image's bins, or None when every pixel misses them."""
    try:
        if type(extrema) is not tuple:
            raise TypeError
        lo, hi = extrema
        if im.type == INT32:
            lo, hi = _int(lo), _int(hi)
        else:
            lo, hi = c_float(lo).value, c_float(hi).value
    except (TypeError, ValueError, OverflowError):
        raise ValueError("min/max not given") from None
    if lo >= hi or not im.xsize or not im.ysize:
        return None
    if im.type == INT32:
        return lo, 0.0, c_float(255.0 / c_float(c_int32(hi - lo).value).value).value
    width = c_float(hi - lo).value
    return 0, lo, c_float(255.0 / width).value if width else math.nan


def _histogram(im, extrema, mask):
    """1024 counts; the first `bands * 256` matter."""
    if mask is not None:
        _image(mask, 2)
        if mask.size != im.size:
            raise _mismatch()
        if mask.mode not in ("1", "L"):
            raise ValueError("bad transparency mask")
        if im.pixelsize == 4 and im.type != UINT8:
            raise _wrong_mode()
    counts, kind, bins = _NO_COUNTS[:], 0, (0, 0.0, 0.0)
    if im.pixelsize == 4 and im.type != UINT8:
        kind = 1 if im.type == INT32 else 2
        bins = _range(im, extrema)
        if bins is None:
            return counts
    # Pillow reads I;16 images as bytes here, so it counts the first half of each row.
    bands = 1 if im.pixelsize < 4 else im.bands
    ptr, n = (mask.buf.ptr, mask.nbytes) if mask is not None else (None, 0)
    size = im.nbytes
    if size:
        check(lib.ti_histogram(kind, bands, im.xsize, im.ysize, im.buf.ptr, size, im.linesize, ptr, n, im.xsize,
                               *bins, counts.buffer_info()[0], 1024))
    return counts


def histogram(self, extrema=None, mask=None):
    return _histogram(self, extrema, mask)[: self.bands * 256].tolist()


def entropy(self, extrema=None, mask=None):
    counts, out = _histogram(self, extrema, mask), c_double()
    check(lib.ti_entropy(counts.buffer_info()[0], self.bands * 256, byref(out), 1))
    return out.value


# -- bounding box, projection, extrema -----------------------------------------------------------
_BYTES3 = 0x00FFFFFF


_U32x2, _U32x4, _Bytes8 = c_uint32 * 2, c_uint32 * 4, c_uint8 * 8
_four = struct.Struct("4I").unpack


def getbbox(self, alpha_only=1):
    if alpha_only is not True and alpha_only is not False:
        alpha_only = _int(alpha_only)
    size = self.linesize * self.ysize
    if not size:
        return None
    mask = 0xFFFFFFFF
    if self.bands == 3:
        mask = _BYTES3
    elif alpha_only and self.mode in ("RGBa", "RGBA", "La", "LA", "PA"):
        mask = 0xFF000000
    out = _U32x4()
    check(lib.ti_bbox(self.buf.ptr, size, self.linesize, self.ysize, self.pixelsize, mask, out, 4))
    left, top, right, bottom = _four(out)
    return (left, top, right, bottom) if bottom else None


def getprojection(self):
    w, h = self.size
    if not self.nbytes:
        return bytes(w), bytes(h)
    src, n, row, px = self.buf.ptr, self.nbytes, self.linesize, self.pixelsize
    if px == 2:  # Pillow looks at bytes here too: the first `w` of each row
        half = ImagingCore("L", self.size, zero=False)
        for y in range(h):
            ctypes.memmove(half.buf.ptr + y * w, src + y * row, w)
        src, n, row, px = half.buf.ptr, half.nbytes, w, 1
    xs, ys = (c_uint8 * w)(), (c_uint8 * h)()
    check(lib.ti_projection(src, n, row, h, px, _BYTES3 if self.bands == 3 else 0xFFFFFFFF, xs, w, ys, h))
    return bytes(xs), bytes(ys)


def getextrema(self):
    if self.bands != 1:
        raise _wrong_mode()
    if not self.nbytes:
        return None
    if self.type == UINT8:
        out = _Bytes8()
        check(lib.ti_extrema_bytes(self.buf.ptr, self.nbytes, 0xFFFFFFFF, out, 8))
        return min(out[:4]), max(out[4:])
    if self.type == I16 and self.mode != "I;16":
        raise _wrong_mode()
    kind = {I16: 0, INT32: 1, FLOAT32: 2}[self.type]
    out = _U32x2()
    check(lib.ti_extrema_wide(kind, self.buf.ptr, self.nbytes, out, 2))
    return tuple(((c_float if kind == 2 else c_int32) * 2).from_buffer(out))


def band_extrema(self):
    """`getextrema` of every band, without splitting them out first."""
    if not self.nbytes:
        return (None,) * self.bands
    out = _Bytes8()
    care = {2: 0xFF0000FF, 3: _BYTES3, 4: 0xFFFFFFFF}[self.bands]
    check(lib.ti_extrema_bytes(self.buf.ptr, self.nbytes, care, out, 8))
    return tuple((out[i], out[i + 4]) for i in ((0, 3) if self.bands == 2 else range(self.bands)))


# -- getcolors ---------------------------------------------------------------------------------
def getcolors(self, maxcolors):
    maxcolors = _int(maxcolors)
    size = 4
    while size <= maxcolors:
        size *= 2
    if size > 1 << 30:
        raise MemoryError
    if self.pixelsize != 4:
        raise _wrong_mode()
    if maxcolors < 0:
        return None
    if not self.nbytes:
        return []
    room = min(maxcolors, self.xsize * self.ysize)
    out, found = Buffer(room * 8), c_uint64()
    mask = _BYTES3 if self.bands == 3 else 0xFFFFFFFF
    check(lib.ti_getcolors(self.buf.ptr, self.nbytes, mask, maxcolors, size, out.ptr, room, byref(found), 1))
    n = found.value
    if n > maxcolors:
        return None
    if connector is not None:
        kind = self.bands if self.type == UINT8 else 6 if self.type == INT32 else 7
        return quietly(lambda: connector.colors(out.ptr, n, kind), n)
    raw = ctypes.string_at(out.ptr, n * 8)
    counts = memoryview(raw).cast("I")[1::2].tolist()
    if self.type != UINT8:
        colors = memoryview(raw).cast("i" if self.type == INT32 else "f")[::2].tolist()
    else:
        colors = zip(*(raw[b::8] for b in ((0, 3) if self.bands == 2 else range(self.bands))))
    return long_list(zip(counts, colors), n)


def quietly(make, n: int) -> list:
    """`make()`, which returns `n` tuples. The collector would scan a long list of new tuples again and again as it
    grows and find nothing, which takes a third of the time, so it waits until the list is done."""
    if n < 50_000 or not gc.isenabled():
        return make()
    gc.disable()
    try:
        return make()
    finally:
        gc.enable()


def long_list(items, n: int) -> list:
    return quietly(lambda: list(items), n)


# -- effects and gradients -----------------------------------------------------------------------
_draws = itertools.count(1)  # C's rand() is unseeded too: each call differs, each process repeats


def effect_mandelbrot(size=(512, 512), extent=(-3.0, -2.5, 2.0, 2.5), quality=100):
    w, h = map(_int, size)
    x0, y0, x1, y1 = map(float, extent)
    quality = _int(quality)
    width, height = x1 - x0, y1 - y0
    if width < 0 or height < 0 or quality < 2:
        raise ValueError("unrecognized argument value")
    out = ImagingCore("L", (w, h), zero=False)

    def step(length, n):  # C divides by zero for a single row or column
        return length / n if n else math.copysign(math.inf, length) if length else math.nan

    check(lib.ti_mandelbrot(w, h, x0, y0, step(width, w - 1), step(height, h - 1), quality, out.buf.ptr, out.nbytes))
    return out


def effect_noise(size, sigma=128.0):
    w, h = map(_int, size)
    out = ImagingCore("L", (w, h), zero=False)
    check(lib.ti_noise(w, h, sigma, next(_draws), out.buf.ptr, out.nbytes))
    return out


def effect_spread(self, distance):
    distance = _int(distance)
    if distance == 0 or not self.nbytes:
        return self.copy()
    out, n = self.like(), self.nbytes
    check(lib.ti_spread(self.buf.ptr, n, self.xsize, self.ysize, self.pixelsize, distance, next(_draws), out.buf.ptr, n))
    if self.palette is not None:
        out.palette = self.palette.copy()
    return out


@functools.cache
def _gradient(radial, mode):
    out = ImagingCore(mode, (256, 256), zero=False)
    check(lib.ti_gradient(radial, {UINT8: 0, INT32: 1, FLOAT32: 2}[out.type], out.buf.ptr, out.nbytes))
    return out


def _fresh_gradient(radial, mode):
    if not isinstance(mode, str):
        raise TypeError(f"argument 1 must be str, not {type(mode).__name__}")
    if mode not in ("1", "F", "I", "L", "P"):
        raise _wrong_mode()
    return _gradient(radial, mode).copy()


def linear_gradient(mode):
    return _fresh_gradient(0, mode)


def radial_gradient(mode):
    return _fresh_gradient(1, mode)


def install(cls, module) -> None:
    cls.chop_invert = chop_invert
    cls.chop_add, cls.chop_subtract = chop_add, chop_subtract
    for name, op in _CHOPS.items():
        setattr(cls, "chop_" + name, _binary_chop(name, op))
    for name, op in (("and", 7), ("or", 8), ("xor", 9)):
        setattr(cls, "chop_" + name, _binary_chop(name, op, bilevel=True))
    for f in (histogram, entropy, getbbox, getprojection, getextrema, band_extrema, getcolors, effect_spread, screen_glow):
        setattr(cls, f.__name__, f)
    by_connector("getbbox", "getcolors")
    for f in (blend, alpha_composite, effect_mandelbrot, effect_noise, linear_gradient, radial_gradient):
        setattr(module, f.__name__, f)
