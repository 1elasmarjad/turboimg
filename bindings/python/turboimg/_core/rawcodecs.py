"""bit, hex, packbits, pcx, sgi, sun, tga, xbm, fli, pcd, bcn and eps codecs."""
from __future__ import annotations

import ctypes
import os

from .buffers import Buffer
from .codec import CONFIG, MEMORY, OVERRUN, UNKNOWN, Decoder, WholeEncoder, address, packed_rows
from .native import check, lib
from .rawrows import RowDecoder

_PACKBITS, _PCX, _SUN, _TGA, _HEX, _XBM = range(6)
_SGI_HEADER, _SGI_NOTE = 512, 20


class _RunDecoder(RowDecoder):
    kind = 0
    a = b = 0

    def decode(self, data):
        ptr, n, keep = address(data)
        check(lib.ti_rle_decode(self.kind, ptr, n, self.row, self.a, self.b, self.st, 8, self.rows.ptr, self.rows.nbytes))
        return self.finish()


class PackbitsDecoder(_RunDecoder):
    kind = _PACKBITS


class SunRleDecoder(_RunDecoder):
    kind = _SUN


class HexDecoder(_RunDecoder):
    kind, offset = _HEX, False


class XbmDecoder(_RunDecoder):
    kind, offset = _XBM, False

    def __init__(self, *args):
        super().__init__("1", "1;R")


class PcxDecoder(_RunDecoder):
    kind = _PCX

    def __init__(self, mode, rawmode, stride):
        super().__init__(mode, rawmode)
        self.row = stride

    def ready(self):
        super().ready()
        # Planes are padded in the file; the unpackers want them closed up.
        planar = self.bits in (2, 4)
        width = (self.xsize + 7) // 8 if planar else self.xsize
        planes = self.bits if planar else self.im.bands
        self.a, self.b = (planes, width) if self.row // planes > width else (1, 0)

    def decode(self, data):
        if (self.xsize * self.bits + 7) // 8 > self.row:
            self.errcode = OVERRUN
            return -1, OVERRUN
        return super().decode(data)


class TgaRleDecoder(_RunDecoder):
    kind = _TGA

    def __init__(self, mode, rawmode, ystep=1, depth=8):
        super().__init__(mode, rawmode)
        self.ystep, self.a = ystep, max(depth, 0) // 8


class SgiRleDecoder(RowDecoder):
    pulls_fd, offset = True, False

    def __init__(self, mode, rawmode, ystep=1, bpc=1):
        super().__init__(mode, rawmode)
        self.ystep, self.bpc = ystep, 1 if bpc == 1 else 2

    def ready(self):
        # Pillow decodes the whole image whatever the tile is.
        self.xoff = self.yoff = 0
        self.xsize, self.ysize = self.im.xsize, self.im.ysize
        super().ready()

    def _fail(self, code):
        self.errcode = code
        return -1, code

    def decode(self, data):
        w, h, bands = self.xsize, self.ysize, self.im.bands
        self.fd.seek(0, os.SEEK_END)
        size = self.fd.tell() - _SGI_HEADER
        if size < 8 * bands * h:
            return self._fail(OVERRUN)
        self.fd.seek(_SGI_HEADER)
        body = self.fd.read(size)
        if len(body) != size:
            return self._fail(UNKNOWN)
        ptr, n, keep = address(body)
        slot = max(w * bands * self.bpc, self.need) + _SGI_NOTE
        out = Buffer(slot * h)
        res = (ctypes.c_uint64 * 2)()
        check(lib.ti_sgi_decode(ptr, n, w, h, bands, self.bpc, slot, out.ptr, out.nbytes, res, 2))
        self.done = 0
        self.show(res[0], out.ptr, slot)
        if res[1]:
            self.errcode = OVERRUN
        return 0, self.errcode


class PcdDecoder(RowDecoder):
    offset = False

    def __init__(self, *args):
        super().__init__("RGB", "YCC;P")

    def decode(self, data):
        ptr, n, keep = address(data)
        check(lib.ti_pcd_decode(ptr, n, self.xsize, self.ysize, self.st, 8, self.rows.ptr, self.rows.nbytes))
        return self.finish()


class _DirectDecoder(Decoder):
    """Writes the image itself, without rows in between."""

    def __init__(self):
        self.st = (ctypes.c_uint64 * 8)()

    def _status(self):
        if self.st[3]:
            self.errcode = -self.st[3]
        return -1 if self.st[2] else self.st[1], self.errcode


class BitDecoder(_DirectDecoder):
    def __init__(self, mode, bits=8, pad=8, fill=0, sign=0, ystep=1):
        if mode != "F":
            raise ValueError("bad image mode")
        super().__init__()
        self.bits, self.pad, self.fill, self.sign, self.ystep = bits, pad, fill, sign, ystep

    def decode(self, data):
        im = self.im
        if im.mode != "F" or not 1 <= self.bits < 32:
            self.errcode = CONFIG
            return -1, CONFIG
        ptr, n, keep = address(data)
        check(lib.ti_bit_decode(
            ptr, n, self.xsize, self.ysize, self.bits, self.pad, self.fill & 3, 1 if self.sign else 0,
            -1 if self.ystep < 0 else 1, self.st, 8, im.wptr(), im.nbytes, im.linesize))
        return self._status()


class FliDecoder(_DirectDecoder):
    def __init__(self, *args):
        super().__init__()

    def decode(self, data):
        im = self.im
        ptr, n, keep = address(data)
        check(lib.ti_fli_decode(ptr, n, self.xsize, self.ysize, im.linesize, self.st, 8, im.wptr(), im.nbytes))
        return self._status()


class BcnDecoder(_DirectDecoder):
    def __init__(self, mode, n, pixel_format=""):
        if n not in _BCN_MODES:
            raise ValueError("block compression type unknown")
        if mode != _BCN_MODES[n]:
            raise ValueError("bad image mode")
        super().__init__()
        self.n, self.signed = n, 1 if (n, pixel_format) in ((5, "BC5S"), (6, "BC6HS")) else 0

    def decode(self, data):
        im = self.im
        ptr, n, keep = address(data)
        check(lib.ti_bcn_decode(
            ptr, n, self.n, self.signed, self.xoff, self.yoff, self.xsize, self.ysize, self.st, 8,
            im.wptr(), im.nbytes, im.linesize))
        return self._status()


_BCN_MODES = {1: "RGBA", 2: "RGBA", 3: "RGBA", 7: "RGBA", 4: "L", 5: "RGB", 6: "RGB"}


class _PackedEncoder(WholeEncoder):
    core = None

    def __init__(self, mode, rawmode):
        if (mode, rawmode) not in _packable:
            self.core.raw_encoder(mode, rawmode)  # raises for a pair that has no packer
            _packable.add((mode, rawmode))
        self.rawmode = rawmode

    def _compress(self, unit, planes, flip):
        ptr, stride, row, keep = packed_rows(self, self.core, self.rawmode)
        h = self.ysize
        if unit is None:
            unit = max(row // self.xsize, 1)
        if planes == 0 and row < unit * self.xsize:  # bits: Pillow reads past the row; here it reads zeros
            row, stride, ptr, keep = self._padded(ptr, stride, row, unit * self.xsize)
        out = Buffer(lib.ti_rle_slot(row, unit, planes) * h)
        size = (ctypes.c_uint64 * 1)()
        check(lib.ti_rle_encode(
            ptr, stride * (h - 1) + row, stride, row, h, unit, planes, flip, out.ptr, out.nbytes, size, 1))
        self._keep = out
        return (ctypes.c_char * size[0]).from_address(out.ptr)

    def _padded(self, ptr, stride, row, want):
        wide = Buffer(want * self.ysize, zero=True)
        for y in range(self.ysize):
            ctypes.memmove(wide.ptr + y * want, ptr + y * stride, row)
        return want, want, wide.ptr, wide


_packable: set = set()


class TgaRleEncoder(_PackedEncoder):
    def __init__(self, mode, rawmode, ystep=1):
        super().__init__(mode, rawmode)
        self.ystep = ystep

    def produce(self, bufsize):
        return self._compress(None, 0, 1 if self.ystep < 0 else 0)


class PcxEncoder(_PackedEncoder):
    def __init__(self, mode, rawmode, bits=8):
        super().__init__(mode, rawmode)

    def produce(self, bufsize):
        from .rawrows import BITS

        bits, planes = BITS.get(self.rawmode, 8), 1
        if bits == 24:
            bits, planes = 8, 3
        return self._compress((self.xsize * bits + 7) // 8, planes, 0)


class XbmEncoder(_PackedEncoder):
    def __init__(self, *args):
        super().__init__("1", "1;R")

    def produce(self, bufsize):
        if bufsize < 6 * (self.xsize + 7) // 8:
            self.errcode = MEMORY
            return b""
        ptr, stride, row, keep = packed_rows(self, self.core, self.rawmode)
        out = Buffer(lib.ti_hextext_size(row * self.ysize, 0))
        check(lib.ti_xbm_encode(ptr, row * self.ysize, out.ptr, out.nbytes))
        self._keep = out
        return (ctypes.c_char * out.nbytes).from_address(out.ptr)


class EpsEncoder(WholeEncoder):
    def __init__(self, *args):
        pass

    def produce(self, bufsize):
        im, h = self.im, self.ysize
        row, skip = self.xsize * im.pixelsize, im.bands == 3
        out = Buffer(lib.ti_hextext_size((row // 4 * 3 if skip else row) * h, 1))
        check(lib.ti_eps_encode(im.buf.ptr, im.nbytes, im.linesize, row, h, 1 if skip else 0, out.ptr, out.nbytes))
        self._keep = out
        return (ctypes.c_char * out.nbytes).from_address(out.ptr)


class BcnEncoder(WholeEncoder):
    def __init__(self, mode, n):
        self.n = n

    def piece(self, bufsize):
        size = 16 if self.n in (2, 3, 5) else 8
        return (bufsize - 1) // size * size

    def produce(self, bufsize):
        im, w, h = self.im, self.xsize, self.ysize
        out = Buffer((w + 3) // 4 * ((h + 3) // 4) * (16 if self.n in (2, 3, 5) else 8))
        check(lib.ti_bcn_encode(
            im.buf.ptr, im.nbytes, w, h, im.linesize, im.pixelsize, 1 if im.mode in ("RGBA", "LA") else 0,
            max(self.n, 0), out.ptr, out.nbytes))
        self._keep = out
        return (ctypes.c_char * out.nbytes).from_address(out.ptr)


_STATUS = {
    OVERRUN: "buffer overrun",
    -2: "broken data stream",
    UNKNOWN: "unrecognized data stream contents",
    CONFIG: "codec configuration error",
    MEMORY: "out of memory",
}


def getcodecstatus(status):
    return _STATUS.get(status)


def install(cls, module) -> None:
    RowDecoder.core = _PackedEncoder.core = module
    module.bit_decoder = BitDecoder
    module.hex_decoder = HexDecoder
    module.hex_encoder = EpsEncoder  # the same function in Pillow
    module.packbits_decoder = PackbitsDecoder
    module.pcx_decoder = PcxDecoder
    module.pcx_encoder = PcxEncoder
    module.sgi_rle_decoder = SgiRleDecoder
    module.sun_rle_decoder = SunRleDecoder
    module.tga_rle_decoder = TgaRleDecoder
    module.tga_rle_encoder = TgaRleEncoder
    module.xbm_decoder = XbmDecoder
    module.xbm_encoder = XbmEncoder
    module.fli_decoder = FliDecoder
    module.pcd_decoder = PcdDecoder
    module.bcn_decoder = BcnDecoder
    module.bcn_encoder = BcnEncoder
    module.eps_encoder = EpsEncoder
    module.getcodecstatus = getcodecstatus
