"""getbbox, getcolors, getextrema, getprojection, histogram, entropy, chops, blend, alpha_composite,
effects, gradients."""
from __future__ import annotations

import operator
from ctypes import c_float

from .image import UINT8, ImagingCore
from .native import check, lib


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
        out = a.like()
    else:
        out = a.like(size=(min(a.xsize, b.xsize), min(a.ysize, b.ysize)))
    check(lib.ti_chop(op, scale, offset, a.buf.ptr, a.nbytes, a.linesize, b.buf.ptr, b.nbytes, b.linesize,
                      out.linesize, out.ysize, out.buf.ptr, out.nbytes))
    return out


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


def install(cls, module) -> None:
    cls.chop_invert = chop_invert
    cls.chop_add, cls.chop_subtract = chop_add, chop_subtract
    for name, op in _CHOPS.items():
        setattr(cls, "chop_" + name, _binary_chop(name, op))
    for name, op in (("and", 7), ("or", 8), ("xor", 9)):
        setattr(cls, "chop_" + name, _binary_chop(name, op, bilevel=True))
    module.blend, module.alpha_composite = blend, alpha_composite
