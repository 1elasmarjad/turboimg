"""Palette methods. A palette is 1 KB, so all but the raw-mode conversions stay in Python."""
from __future__ import annotations

import ctypes
from operator import index

from .image import MODES, Palette
from .native import check, lib
from .pointers import raw_bytes
from .raw import find_packer, find_unpacker

# Raw modes whose bytes are the palette's own; the rest go through the engine.
_SAME = {"RGBX", "RGBA", "CMYK"}


def putpalette(self, mode: str, rawmode: str, data) -> None:
    if self.mode not in ("L", "LA", "P", "PA") or mode not in MODES:
        raise ValueError("unrecognized image mode")
    found = None if rawmode in ("P;2L", "P;4L") else find_unpacker(mode, rawmode)
    if found is None:
        raise ValueError("unrecognized raw mode")
    data = data if type(data) is bytes else bytes(memoryview(data))
    op, bits = found
    size = len(data) * 8 // bits
    if size > 256:
        raise ValueError("invalid palette size")
    if mode not in ("RGB", "RGBA", "CMYK"):
        raise ValueError("unrecognized image mode")
    pal = Palette(mode)
    pal.size = size
    if rawmode in _SAME:
        pal.data[: size * 4] = data[: size * 4]
    elif rawmode == "RGB":
        table = pal.data
        n = size * 3
        table[0 : size * 4 : 4], table[1 : size * 4 : 4], table[2 : size * 4 : 4] = data[0:n:3], data[1:n:3], data[2:n:3]
    elif size:
        check(lib.ti_unpack(op, data, len(data), len(data), pal.ptr, 1024, 1024, size, 1, 0))
    self.palette = pal
    if self.mode == "L":
        self.mode = "P"
    elif self.mode == "LA":
        self.mode = "PA"


def getpalette(self, mode: str = "RGB", rawmode: str | None = None) -> bytes:
    rawmode = mode if rawmode is None else rawmode
    if self.palette is None:
        raise ValueError("image has no palette")
    found = find_packer(mode, rawmode)
    if found is None:
        raise ValueError("unrecognized raw mode")
    pal, (op, bits) = self.palette, found
    size = pal.size
    if bits == 32 and rawmode in _SAME:
        return bytes(pal.data[: size * 4])
    if rawmode == "RGB" and mode != "CMYK":
        out = bytearray(size * 3)
        n = size * 4
        out[0::3], out[1::3], out[2::3] = pal.data[0:n:4], pal.data[1:n:4], pal.data[2:n:4]
        return bytes(out)
    # Narrow raw modes read the table as if it were one byte a pixel, as Pillow does.
    n = size * bits // 8
    out, ptr = raw_bytes(n)
    if n:
        room, work = raw_bytes((size * bits + 7) // 8)
        check(lib.ti_pack(op, pal.ptr, 1024, 1024, work, len(room), len(room), size, 1, 0))
        ctypes.memmove(ptr, work, n)
    return out


def getpalettemode(self) -> str:
    if self.palette is None:
        raise ValueError("image has no palette")
    return self.palette.mode


def putpalettealpha(self, i: int, alpha: int = 0) -> None:
    i, alpha = index(i), index(alpha)
    if self.palette is None:
        raise ValueError("image has no palette")
    if not 0 <= i < 256:
        raise ValueError("palette index out of range")
    self.palette.mode = "RGBA"
    self.palette.data[i * 4 + 3] = alpha & 255


def putpalettealphas(self, alphas) -> None:
    values = bytes(memoryview(alphas))
    if self.palette is None:
        raise ValueError("image has no palette")
    if len(values) > 256:
        raise ValueError("palette index out of range")
    self.palette.mode = "RGBA"
    self.palette.data[3 : len(values) * 4 : 4] = values


def install(cls, module) -> None:
    for f in (putpalette, getpalette, getpalettemode, putpalettealpha, putpalettealphas):
        setattr(cls, f.__name__, f)
