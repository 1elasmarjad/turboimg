"""filter, gaussian_blur, box_blur, unsharp_mask, rankfilter, modefilter, expand."""
from __future__ import annotations

import ctypes
import operator

from .image import FLOAT32, INT32, UINT8
from .native import BAD_MODE, check, lib

_INT_MAX, _INT_MIN = 2**31 - 1, -(2**31)
_BLUR_MODES = frozenset(("L", "LA", "La", "RGB", "RGBA", "RGBa", "RGBX", "CMYK"))
_BLUR_ERRORS = {
    -10: "number of passes must be greater than zero",
    -11: "radius must be >= 0",
    -12: "radius too large",
}
# Below this a blur runs on the calling thread and has no use for a scratch image.
_SCRATCH_MIN = 1 << 13


# -- arguments, the way PyArg_ParseTuple reads them --------------------------------
def _int(x) -> int:
    x = operator.index(x)
    if x > _INT_MAX:
        raise OverflowError("signed integer is greater than maximum")
    if x < _INT_MIN:
        raise OverflowError("signed integer is less than minimum")
    return x


def _float(x) -> float:
    return ctypes.c_float(x).value


def _pair(x, convert):
    if not isinstance(x, (tuple, list)):
        raise TypeError(f"argument 1 must be 2-item tuple, not {type(x).__name__}")
    if len(x) != 2:
        raise TypeError(f"argument 1 must be tuple of length 2, not {len(x)}")
    return convert(x[0]), convert(x[1])


# -- blur --------------------------------------------------------------------------
def _blur(self, fn, *args):
    """Runs `fn(src, layout, *args, out, scratch)`."""
    out = self.like()
    if not self.xsize or not self.ysize:
        return out
    usable = self.mode in _BLUR_MODES
    n, stride, h, px = (self.nbytes, self.linesize, self.ysize, self.pixelsize) if usable else (0, 0, 0, 1)
    scratch = self.like() if n > _SCRATCH_MIN else None
    status = fn(
        self.buf.ptr, n, stride, h, px, *args, out.buf.ptr, n, scratch.buf.ptr if scratch else None, n if scratch else 0)
    if status in _BLUR_ERRORS:
        raise ValueError(_BLUR_ERRORS[status])
    return scratch if check(status if usable else BAD_MODE) == 2 else out


def gaussian_blur(self, radius, passes=3):
    return _blur(self, lib.ti_blur, *_pair(radius, _float), _int(passes), True)


def box_blur(self, radius, n=1):
    return _blur(self, lib.ti_blur, *_pair(radius, _float), _int(n), False)


def unsharp_mask(self, radius, percent, threshold):
    return _blur(self, lib.ti_unsharp, _float(radius), _int(percent), _int(threshold))


# -- convolution -------------------------------------------------------------------
def _floats(x, length: int):
    if not (hasattr(type(x), "__getitem__") and hasattr(type(x), "__len__")) or isinstance(x, dict):
        raise TypeError("argument must be a sequence")
    if len(x) != length:
        raise ValueError("bad kernel size")
    return (ctypes.c_float * length)(*x)


def filter(self, size, divisor, offset, kernel):
    w, h = _pair(size, _int)
    divisor, offset = _float(divisor), _float(offset)
    k = _floats(kernel, w * h)
    if self.type == FLOAT32:
        raise ValueError("image has wrong mode")
    if self.xsize < w or self.ysize < h:
        return self.copy()
    if w not in (3, 5) or w != h:
        raise ValueError("bad kernel size")
    out = self.like()
    n = self.nbytes
    check(lib.ti_convolve(
        self.buf.ptr, n, self.linesize, self.ysize, self.pixelsize, self.bands if self.type == UINT8 else 0,
        self.mode == "I;16B", w, k, len(k), divisor, offset, out.buf.ptr, n))
    return out


# -- rank and mode -----------------------------------------------------------------
_RANK_KINDS = {UINT8: 0, INT32: 1, FLOAT32: 2}


def _window(self, size: int) -> None:
    """RankFilter.c allocates `size * size` floats and refuses what an int can't hold."""
    if self.type not in _RANK_KINDS:
        raise ValueError("image has wrong mode")
    if not size & 1:
        raise ValueError("bad filter size")
    if size < 0 or size * size * 4 > _INT_MAX:
        raise ValueError("filter size too large")


def _rank(self, size: int, rank: int, edges: bool, out):
    if out.xsize and out.ysize:
        n = self.nbytes
        check(lib.ti_rank(
            self.buf.ptr, n, self.xsize, self.ysize, self.pixelsize, _RANK_KINDS[self.type], self.bands, size, rank, edges,
            out.buf.ptr, out.nbytes))
    if self.palette is not None:
        out.palette = self.palette.copy()
    return out


def expand(self, margin):
    m = _int(margin)
    if m == 0:
        return self.copy()
    if m < 0:
        raise ValueError("bad kernel size")
    if m * m * 4 > _INT_MAX:
        raise ValueError("filter size too large")
    size = self.xsize + 2 * m, self.ysize + 2 * m
    if self.xsize and self.ysize:
        out = self.like(size=size)
        check(lib.ti_expand(self.buf.ptr, self.nbytes, self.xsize, self.ysize, self.pixelsize, m, out.buf.ptr, out.nbytes))
    else:
        out = type(self)(self.mode, size)
    if self.palette is not None:
        out.palette = self.palette.copy()
    return out


def rankfilter(self, size, rank):
    size, rank = _int(size), _int(rank)
    if self.bands != 1:
        raise ValueError("image has wrong mode")
    _window(self, size)
    if rank < 0 or rank >= size * size:
        raise ValueError("bad rank value")
    return _rank(self, size, rank, False, self.like(size=(self.xsize - size + 1, self.ysize - size + 1)))


def rank_all_bands(self, size, rank):
    """`expand(size // 2)` and `rankfilter` in one step, for every band at once."""
    m = _int(size // 2)
    if m < 0:
        raise ValueError("bad kernel size")
    if m * m * 4 > _INT_MAX:
        raise ValueError("filter size too large")
    size, rank = _int(size), _int(rank)
    _window(self, size)
    if rank < 0 or rank >= size * size:
        raise ValueError("bad rank value")
    if not self.xsize or not self.ysize:
        return self.copy()
    return _rank(self, size, rank, True, self.like())


def modefilter(self, size):
    if self.bands != 1:
        _int(size)
        raise ValueError("image has wrong mode")
    return mode_all_bands(self, size)


def mode_all_bands(self, size):
    size = _int(size)
    if self.type != UINT8:
        raise ValueError("image has wrong mode")
    out = self.like()
    n = self.nbytes
    radius = max(0, size // 2)
    check(lib.ti_mode(self.buf.ptr, n, self.xsize, self.ysize, self.pixelsize, self.bands, radius, out.buf.ptr, n))
    if self.palette is not None:
        out.palette = self.palette.copy()
    return out


def install(cls, module) -> None:
    cls.gaussian_blur = gaussian_blur
    cls.box_blur = box_blur
    cls.unsharp_mask = unsharp_mask
    cls.filter = filter
    cls.expand = expand
    cls.modefilter = modefilter
    cls.mode_all_bands = mode_all_bands
    cls.rankfilter = rankfilter
    cls.rank_all_bands = rank_all_bands
