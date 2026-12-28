"""gif_decoder, gif_encoder."""
from __future__ import annotations

import ctypes

from .buffers import Buffer
from .codec import CONFIG, Decoder, WholeEncoder, address, packed_rows
from .native import check, lib

_WORDS = lib.ti_gif_state_words()
_PAD = 4200
_TABLE = 1 << 20
_tables: list = []  # LZW dictionaries. The encoder leaves them zeroed, so they are ready for the next call.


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


class GifEncoder(WholeEncoder):
    core = None  # the `_imaging` module, for modes that need packing first

    def __init__(self, mode, rawmode, bits=8, interlace=0):
        if (mode, rawmode) not in _DIRECT:
            self.core.raw_encoder(mode, rawmode)  # raises for a pair that has no packer
        self.rawmode, self.bits, self.interlace = rawmode, bits, interlace

    def piece(self, bufsize):
        return bufsize - (bufsize % 256 == 1)  # one byte can't hold a block

    def produce(self, bufsize):
        if bufsize < 5:
            self.errcode = CONFIG
            return b""
        w, h = self.xsize, self.ysize
        ptr, stride, _, keep = packed_rows(self, self.core, self.rawmode)
        need = (ctypes.c_uint64 * 2)()
        check(lib.ti_gif_encode_bounds(w, h, bufsize, need, 2))
        work, out = Buffer(need[0]), Buffer(need[1])
        table = _tables.pop() if _tables else (ctypes.c_uint16 * _TABLE)()
        check(lib.ti_gif_encode(
            ptr, stride * (h - 1) + w, stride, w, h, self.bits, 1 if self.interlace else 0, bufsize,
            ctypes.addressof(table), _TABLE, work.ptr, need[0], out.ptr, need[1], need, 1))
        _tables.append(table)
        self._keep = out
        return (ctypes.c_char * need[0]).from_address(out.ptr)


_DIRECT = {("L", "L"), ("P", "P"), ("P", "L")}


def install(cls, module) -> None:
    module.gif_decoder = GifDecoder
    module.gif_encoder = GifEncoder
    GifEncoder.core = module
