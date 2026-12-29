"""Between packed rows and an image. The codecs here work on rows the way a file packs them; the tables
and kernels of `raw.py` turn them into pixels."""
from __future__ import annotations

import ctypes

from .buffers import Buffer
from .codec import Decoder, ahead
from .native import check, lib
from .pointers import Pinned
from .raw import _BAND, INT_MAX, find_unpacker, row_bytes

_PLANAR = ("P;2L", "P;4L")


class RowDecoder(Decoder):
    """A decoder that fills `rows`, the packed rows of the whole image, a call at a time."""

    ystep = 1
    offset = True  # some of Pillow's decoders ignore where in the image their tile is
    row = 0  # bytes per packed row, when the file says so itself

    def __init__(self, mode, rawmode):
        found = find_unpacker(mode, rawmode)
        if found is None:
            raise ValueError("unknown raw mode for given image mode")
        self.op, self.bits = found
        self.rawmode = rawmode
        self.done = 0  # rows unpacked so far
        self.st = (ctypes.c_uint64 * 8)()

    def ready(self):
        if self.xsize > (INT_MAX if self.rawmode in _PLANAR else INT_MAX // self.bits) - 7 or self.row < 0:
            raise MemoryError
        self.need = row_bytes(self.rawmode, self.bits, self.xsize)
        self.row = self.row or self.need
        self.rows = Buffer(self.row * self.ysize)

    def show(self, upto: int, ptr: int | None = None, slot: int | None = None) -> None:
        """Puts packed rows `done..upto` in the image. They start `slot` bytes apart at `ptr`."""
        first, self.done = self.done, upto
        n = upto - first
        if n <= 0:
            return
        slot = slot or self.row
        src = (ptr or self.rows.ptr) + first * slot
        if self.need > slot:  # Pillow reads past the row here; these read zeros
            wide = Buffer(self.need * n, zero=True)
            for y in range(n):
                ctypes.memmove(wide.ptr + y * self.need, src + y * slot, slot)
            src, slot = wide.ptr, self.need
        im, w = self.im, self.xsize
        x, y = (self.xoff, self.yoff) if self.offset else (0, 0)
        flip = self.ystep < 0
        y += self.ysize - upto if flip else first
        line, px = im.linesize, im.pixelsize
        to = im.overwrite() if n == im.ysize and w == im.xsize and self.op < _BAND else im.wptr()
        check(lib.ti_unpack(
            self.op, src, slot * n, slot, to + y * line + x * px, (n - 1) * line + w * px, line, w, n, flip))

    def finish(self):
        """What `decode` returns after a call that updated `st`."""
        st = self.st
        self.show(st[0] // self.row)
        self.errcode = -st[3]
        return -1 if st[2] else st[1], self.errcode


def planes_at_once(image, offset: int, planes: int) -> bool:
    """Fills an opened image from bottom-up planes that start at `offset`. False when they aren't all there."""
    im, (w, h) = image.im, image.size
    want = w * h * planes
    if not want or (im.mode, planes) not in (("RGB", 3), ("RGBA", 4)) or im.size != (w, h) or hasattr(image, "load_read"):
        return False
    image.fp.seek(offset)
    data = ahead(image.fp)
    if data is None:
        data = image.fp.read(want) if want < 1 << 26 else b""
    if len(data) < want:
        return False
    pin = Pinned(data)
    check(lib.ti_unpack_planes(pin.ptr, want, planes, w, h, 1, im.overwrite(), im.nbytes))
    return True
