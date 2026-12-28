"""getbbox, getcolors, getextrema, getprojection, histogram, entropy, chops, blend, alpha_composite,
effects, gradients."""
from __future__ import annotations

from .native import check, lib


def chop_invert(self):
    out = self.like()
    n = self.nbytes
    check(lib.ti_invert(self.buf.ptr, n, self.linesize, self.ysize, out.buf.ptr, n))
    return out


def install(cls, module) -> None:
    cls.chop_invert = chop_invert
