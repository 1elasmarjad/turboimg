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
from .modes import FLOAT32, I16, INT32, MODES, UINT8, Palette
from .native import address, connector
from .pyimages import LIMIT

__all__ = ["FLOAT32", "I16", "INT32", "MODES", "UINT8", "ImagingCore", "Palette"]


def _plain_size(size) -> tuple[int, int]:
    x, y = size
    return index(x), index(y)


if connector is not None:
    Core = connector.Core
    connector.images(
        tuple((*(mode, *what), mode == "I;16B", mode in ("P", "PA"), mode in ("RGBa", "RGBA", "La", "LA", "PA")) for mode, what in MODES.items()),
        Palette, planner.run, storage.describe, _plain_size, address("ti_fill"), LIMIT)
else:
    from .pyimages import Core


class ImagingCore(Core):
    """`Core` makes and frees images, and has `mode`, `size`, `buf`, `plan`, `like()` and their kind."""

    __slots__ = () if connector is None else ("__weakref__",)

    def force(self) -> None:
        """Does whatever work has been put off: a plan, or the clearing of new memory."""
        if self.plan is not None:
            planner.run(self)
        self.buf.ptr  # noqa: B018

    # -- memory ---------------------------------------------------------------
    @property
    def swapped(self) -> bool:
        """Whether 16-bit pixels are stored high byte first."""
        return self.mode == "I;16B"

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

    def take(self, buf: Buffer) -> None:
        """Makes a new buffer, filled by the caller, this image's own."""
        self.adopt(buf)
        buf.shares -= 1

    def view(self) -> memoryview:
        """Read-only bytes of the whole raster. Valid while this image is alive and unwritten."""
        return memoryview((ctypes.c_char * self.nbytes).from_address(self.buf.ptr)).cast("B").toreadonly()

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


def by_connector(*names: str) -> None:
    """`Core` has these in C for the usual case. Ours take the rest, under the name `py_...`."""
    if connector is not None:
        for name in names:
            setattr(ImagingCore, "py_" + name, ImagingCore.__dict__[name])
            delattr(ImagingCore, name)


by_connector("copy", "wptr", "force")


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
