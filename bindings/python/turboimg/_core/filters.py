"""filter, gaussian_blur, box_blur, unsharp_mask, rankfilter, modefilter, expand."""
from __future__ import annotations

import ctypes
import operator

from .image import I16, INT32, UINT8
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
        raise TypeError(f"argument 1 must be sequence of length 2, not {len(x)}")
    return convert(x[0]), convert(x[1])


# -- blur --------------------------------------------------------------------------
def _blur(self, radius, passes: int, gaussian: bool):
    out = self.like()
    if not self.xsize or not self.ysize:
        return out
    n = self.nbytes
    usable = self.mode in _BLUR_MODES
    xr, yr = radius
    big = usable and n > _SCRATCH_MIN and yr
    scratch = self.like() if big else None
    status = lib.ti_blur(
        self.buf.ptr, n if usable else 0, self.linesize, self.ysize if usable else 0, self.pixelsize, xr, yr, passes,
        gaussian, out.buf.ptr, n if usable else 0, scratch.buf.ptr if big else None, n if big else 0,
    )
    if status in _BLUR_ERRORS:
        raise ValueError(_BLUR_ERRORS[status])
    return scratch if check(status if usable else BAD_MODE) == 2 else out


def gaussian_blur(self, radius, passes=3):
    return _blur(self, _pair(radius, _float), _int(passes), True)


def box_blur(self, radius, n=1):
    return _blur(self, _pair(radius, _float), _int(n), False)


def install(cls, module) -> None:
    cls.gaussian_blur = gaussian_blur
    cls.box_blur = box_blur
