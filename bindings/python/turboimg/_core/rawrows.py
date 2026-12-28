"""Between packed rows and an image. The codecs here work on rows the way a file packs them, and hand
them to `core.raw_decoder`, which knows every raw mode."""
from __future__ import annotations

import ctypes

from .buffers import Buffer
from .codec import Decoder

_INT_MAX = 2**31 - 1
_BY_BITS = {
    1: "1 1;I 1;R 1;IR P;1",
    2: "L;2 L;2I L;2R L;2IR P;2 P;2L",
    4: "L;4 L;4I L;4R L;4IR P;4 P;4L",
    12: "I;12",
    16: "L;16 L;16B LX LA LA;L La PX PA PA;L RGB;15 BGR;15 RGB;16 BGR;16 RGB;4B BGR;5 RGBA;15 R;16L G;16L B;16L "
        "R;16B G;16B B;16B BGRA;15 BGRA;15Z RGBA;4B A;16L A;16B R;16N G;16N B;16N A;16N I;16 I;16S I;16B I;16BS "
        "I;16N I;16NS F;16 F;16S F;16B F;16BS F;16N F;16NS I;16L I;16R",
    24: "RGB RGB;L RGB;R BGR YCC;P YCbCr YCbCr;L LAB HSV",
    32: "RGBX RGBX;L RGBA;L BGRX BGXR XRGB XBGR CMYK LA;16B RGBA RGBa BGRa RGBA;I BGRA BGAR ARGB ABGR YCCA;P aRGB "
        "aBGR CMYK;I CMYK;L YCbCrX YCbCrK I I;32 I;32S I;32B I;32BS I;32N I;32NS F F;32 F;32S F;32B F;32BS F;32N "
        "F;32NS F;32F F;32BF F;32NF",
    40: "RGBXX RGBAX RGBaX CMYKX",
    48: "RGB;16L RGB;16B RGBXXX RGBAXX RGBaXX RGB;16N CMYKXX",
    64: "RGBX;16L RGBX;16B RGBa;16L RGBa;16B RGBA;16L RGBA;16B BGRA;16L BGRA;16B RGBX;16N RGBa;16N RGBA;16N CMYK;16L "
        "CMYK;16B CMYK;16N F;64F F;64BF F;64NF",
}
BITS = {name: bits for bits, names in _BY_BITS.items() for name in names.split()}  # the rest take 8
PLANES = {"P;2L": 2, "P;4L": 4}
_known: set = set()


def raw_bits(core, mode: str, rawmode: str) -> int:
    """Bits per pixel of a raw mode. Raises Pillow's ValueError if `mode` can't be unpacked from it."""
    if (mode, rawmode) not in _known:
        core.raw_decoder(mode, rawmode)
        _known.add((mode, rawmode))
    return BITS.get(rawmode, 8)


def row_bytes(bits: int, rawmode: str, width: int) -> int:
    planes = PLANES.get(rawmode)
    if planes:
        if width > _INT_MAX - 7:
            raise MemoryError
        return planes * ((width + 7) // 8)
    if width > _INT_MAX // bits - 7:
        raise MemoryError
    return (bits * width + 7) // 8


def view(ptr: int, n: int):
    return memoryview((ctypes.c_char * n).from_address(ptr))


class RowDecoder(Decoder):
    """A decoder that fills `rows`, the packed rows of the whole image, a call at a time."""

    core = None
    ystep = 1
    offset = True  # some of Pillow's decoders ignore where in the image their tile is
    row = 0  # bytes per packed row, when the file says so itself

    def __init__(self, mode, rawmode):
        self.bits = raw_bits(self.core, mode, rawmode)
        self.mode, self.rawmode = mode, rawmode
        self.done = 0  # rows unpacked so far
        self.st = (ctypes.c_uint64 * 8)()

    def ready(self):
        self.need = row_bytes(self.bits, self.rawmode, self.xsize)
        if self.row == 0:
            self.row = self.need
        if self.row < 0:
            raise MemoryError
        self.rows = Buffer(self.row * self.ysize)

    def show(self, upto: int, ptr: int | None = None, slot: int | None = None) -> None:
        """Puts packed rows `done..upto` in the image."""
        first, self.done = self.done, upto
        if upto <= first:
            return
        slot = slot or self.row
        data = view((ptr or self.rows.ptr) + first * slot, (upto - first) * slot)
        if self.need > slot:
            data = b"".join(bytes(data[i:i + slot]).ljust(self.need, b"\0") for i in range(0, len(data), slot))
            slot = self.need
        step = -1 if self.ystep < 0 else 1
        x, y = (self.xoff, self.yoff) if self.offset else (0, 0)
        top, bottom = (first, upto) if step > 0 else (self.ysize - upto, self.ysize - first)
        raw = self.core.raw_decoder(self.mode, self.rawmode, 0 if slot == self.need else slot, step)
        raw.setimage(self.im, (x, y + top, x + self.xsize, y + bottom))
        raw.decode(data)

    def finish(self):
        """What `decode` returns after a call that updated `st`."""
        st = self.st
        self.show(st[0] // self.row)
        self.errcode = -st[3]
        return -1 if st[2] else st[1], self.errcode
