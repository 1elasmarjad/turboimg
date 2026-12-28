"""filter, gaussian_blur, box_blur, unsharp_mask, rankfilter, modefilter, expand."""
from __future__ import annotations

import ctypes
import operator

from .image import FLOAT32, UINT8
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


def install(cls, module) -> None:
    cls.gaussian_blur = gaussian_blur
    cls.box_blur = box_blur
    cls.unsharp_mask = unsharp_mask
    cls.filter = filter
