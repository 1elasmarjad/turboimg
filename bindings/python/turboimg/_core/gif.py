"""gif_decoder, gif_encoder."""
from __future__ import annotations

import ctypes

from .buffers import Buffer
from .codec import Decoder, address
from .native import check, lib

_WORDS = lib.ti_gif_state_words()
_PAD = 4200


class GifDecoder(Decoder):
    def __init__(self, mode, bits=8, interlace=0, transparency=-1):
        if mode not in ("L", "P"):
            raise ValueError("bad image mode")
        self.bits, self.interlace, self.transparency = bits, interlace, transparency
        self._st = None

    def decode(self, data):
        ptr, n, keep = address(data)
        im = self.im
        w, h = self.xsize, self.ysize
        if self._st is None:
            self._st = Buffer(_WORDS * 8)
            ctypes.memset(self._st.ptr, 0, 128)
            self._words = (ctypes.c_uint64 * 16).from_address(self._st.ptr)
            self._lin = Buffer(w * h + _PAD)
        work = Buffer(n + 24)
        check(lib.ti_gif_decode(
            ptr, n, self._st.ptr, _WORDS, work.ptr, n + 24, self._lin.ptr, w * h + _PAD,
            im.wptr(), im.nbytes, im.linesize, self.xoff, self.yoff, w, h,
            self.bits, 1 if self.interlace else 0, self.transparency))
        return ctypes.c_int64(self._words[13]).value, ctypes.c_int64(self._words[12]).value


def install(cls, module) -> None:
    module.gif_decoder = GifDecoder
