"""`ImagingCore`: one image's pixels, laid out the way Pillow's C core lays them out.

Rows are contiguous with no padding. `1`, `L` and `P` take 1 byte a pixel (`1` stores 0 or 255),
`I;16*` take 2, and every other mode takes 4: `I` is int32, `F` float32, `RGB` is R,G,B,255, and
`LA`, `La` and `PA` are L,L,L,A.

Kernels read through `ptr` and write through `wptr()`. `copy()` shares the buffer; the first write
to either image splits them.
"""
from __future__ import annotations

import ctypes
from operator import index

from . import plan as planner
from . import storage, view
from .buffers import Buffer, copy

UINT8, INT32, FLOAT32, I16 = 0, 1, 2, 3
# mode -> (type, bands, bytes per pixel)
MODES = {
    "1": (UINT8, 1, 1), "L": (UINT8, 1, 1), "P": (UINT8, 1, 1),
    "I": (INT32, 1, 4), "F": (FLOAT32, 1, 4),
    "I;16": (I16, 1, 2), "I;16L": (I16, 1, 2), "I;16B": (I16, 1, 2), "I;16N": (I16, 1, 2),
    "LA": (UINT8, 2, 4), "La": (UINT8, 2, 4), "PA": (UINT8, 2, 4),
    "RGB": (UINT8, 3, 4), "YCbCr": (UINT8, 3, 4), "LAB": (UINT8, 3, 4), "HSV": (UINT8, 3, 4),
    "RGBA": (UINT8, 4, 4), "RGBX": (UINT8, 4, 4), "RGBa": (UINT8, 4, 4), "CMYK": (UINT8, 4, 4),
}


_BLACK = b"\0\0\0\xff" * 256


class Palette:
    """256 RGBA entries, four bytes each."""

    __slots__ = ("mode", "size", "data")

    def __init__(self, mode: str = "RGB"):
        if mode not in ("RGB", "RGBA", "CMYK"):
            raise ValueError("unrecognized image mode")
        self.mode = mode
        self.size = 0
        self.data = bytearray(_BLACK)

    def copy(self) -> Palette:
        new = object.__new__(Palette)
        new.mode, new.size, new.data = self.mode, self.size, bytearray(self.data)
        return new

    @property
    def ptr(self) -> int:
        return ctypes.addressof(ctypes.c_char.from_buffer(self.data))


class ImagingCore:
    __slots__ = ("mode", "size", "xsize", "ysize", "type", "bands", "pixelsize", "linesize", "buf",
                 "palette", "readonly", "plan", "cells", "layout", "cview", "__weakref__")

    def __init__(self, mode: str, size: tuple[int, int], zero: bool = True, buf: Buffer | None = None,
                 plan=None):
        try:
            self.type, self.bands, px = MODES[mode]
        except KeyError:
            raise ValueError("unrecognized image mode") from None
        x, y = size
        if x < 0 or y < 0:
            raise ValueError("bad image size")
        if x > (2**31 - 1) // 4 - 1:
            raise MemoryError
        self.mode, self.xsize, self.ysize, self.size = mode, x, y, (x, y)
        self.pixelsize, self.linesize = px, x * px
        self.palette = Palette("RGB") if mode in ("P", "PA") else None
        self.readonly = 0
        self.plan = plan  # work not done yet; `buf` is missing until someone asks for it
        if plan is None:
            self.buf = Buffer(x * px * y, zero) if buf is None else buf
        self.cells = None  # views for single-pixel access, made on first use
        self.layout = storage.describe(x * px, y) if storage.watching else None

    def __getattr__(self, name):
        if name == "buf" and self.plan is not None:
            return planner.run(self)
        raise AttributeError(f"'ImagingCore' object has no attribute {name!r}")

    def force(self) -> None:
        """Does whatever work has been put off."""
        if self.plan is not None:
            planner.run(self)

    # -- memory ---------------------------------------------------------------
    @property
    def nbytes(self) -> int:
        return self.linesize * self.ysize

    @property
    def swapped(self) -> bool:
        """Whether 16-bit pixels are stored high byte first."""
        return self.mode == "I;16B"

    @property
    def rptr(self) -> int:
        """Address for reading."""
        return self.buf.ptr

    def wptr(self) -> int:
        """Address for writing in place. Splits from any copy that shares the buffer."""
        buf = self.buf
        if buf.shares > 1 and buf.waiting is not None:
            view.settle(buf)
        if buf.shares > 1:
            new = Buffer(self.nbytes)
            copy(new.ptr, buf.ptr, self.nbytes)
            buf.shares -= 1
            self._switch(new)
            return new.ptr
        return buf.ptr

    def _switch(self, buf: Buffer) -> None:
        """The only way to change `buf`: whoever holds views of the old one must let go."""
        self.buf = buf
        if self.cells is not None:
            self.cells.grid = self.cells = None

    def overwrite(self) -> int:
        """`wptr` for a caller about to write every pixel: a shared buffer is dropped, not copied."""
        if self.plan is not None:
            self.plan.drop()
            self.buf, self.plan = Buffer(self.nbytes), None
        buf = self.buf
        if buf.shares > 1:
            buf.shares -= 1
            self._switch(Buffer(self.nbytes))
        return self.buf.unread()

    def adopt(self, buf: Buffer) -> None:
        """Takes on another image's pixels, shared until either side writes."""
        buf.shares += 1
        self.buf.shares -= 1
        self._switch(buf)

    def like(self, mode: str | None = None, size: tuple[int, int] | None = None) -> ImagingCore:
        """A new image to write a result into. Its pixels start undefined."""
        return ImagingCore(mode or self.mode, size or self.size, zero=False)

    def view(self) -> memoryview:
        """Read-only bytes of the whole raster. Valid while this image is alive and unwritten."""
        return memoryview((ctypes.c_char * self.nbytes).from_address(self.buf.ptr)).cast("B").toreadonly()

    def __del__(self):
        plan = getattr(self, "plan", None)
        if plan is not None:
            plan.drop()
            return
        buf = getattr(self, "buf", None)
        if buf is not None:
            buf.shares -= 1

    # -- the few things every domain needs ------------------------------------
    def copy(self) -> ImagingCore:
        buf = self.buf
        if not buf.stable:  # someone else's memory can change under us
            new = self.like()
            copy(new.buf.ptr, buf.ptr, self.nbytes)
        else:
            buf.shares += 1
            new = ImagingCore(self.mode, self.size, buf=buf)
        if self.palette is not None:
            new.palette = self.palette.copy()
        return new

    def isblock(self) -> bool:
        return self.layout is not None and self.layout.single

    @property
    def ptr(self):
        """A capsule for C extensions built against Pillow; see `cstruct`."""
        from .cstruct import capsule

        return capsule(self)


def new(mode: str, size: tuple[int, int]) -> ImagingCore:
    return ImagingCore(mode, (index(size[0]), index(size[1])))


def new_block(mode: str, size: tuple[int, int]) -> ImagingCore:
    im = ImagingCore(mode, size)
    if im.nbytes >= 2**31:
        raise MemoryError
    im.layout = storage.Layout(True, True)
    return im


def install(cls, module) -> None:
    module.ImagingCore = cls
    module.new = new
    module.new_block = new_block
