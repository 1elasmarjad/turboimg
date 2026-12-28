"""`core.font`: text in a bitmap font (PIL's own `.pil` format)."""
from __future__ import annotations

import struct
from array import array

from .cargs import parse
from .native import MALFORMED, check, lib

_INT_MAX, _INT_MIN = 2**31 - 1, -(2**31)


def _bytes(text) -> bytes:
    """C strings: Latin-1, up to the first NUL. Pillow reads anything but str and bytes as empty."""
    raw = text.encode("latin-1") if type(text) is str else bytes(text) if isinstance(text, bytes) else b""
    end = raw.find(0)
    return raw if end < 0 else raw[:end]


class ImagingFont:
    """256 glyphs cut from one bitmap. Each has an advance, a target box and a source box."""

    __slots__ = ("bitmap", "ysize", "baseline", "_table", "_dx")

    def __init__(self, bitmap, glyphdata):
        if type(bitmap).__name__ != "ImagingCore":
            raise TypeError(f"argument 1 must be ImagingCore, not {type(bitmap).__name__}")
        with memoryview(glyphdata) as view:
            data = bytes(view)
        if len(data) != 256 * 20:
            raise ValueError("descriptor table has wrong size")
        table = array("i", struct.unpack(">2560h", data))
        w, h = bitmap.size
        top = bottom = 0
        for i in range(0, 2560, 10):
            # A glyph never reaches past the bitmap: its target box shrinks with its source box.
            if table[i + 6] < 0:
                table[i + 2] -= table[i + 6]
                table[i + 6] = 0
            if table[i + 7] < 0:
                table[i + 3] -= table[i + 7]
                table[i + 7] = 0
            if table[i + 8] > w:
                table[i + 4] -= table[i + 8] - w
                table[i + 8] = w
            if table[i + 9] > h:
                table[i + 5] -= table[i + 9] - h
                table[i + 9] = h
            top = min(top, table[i + 3])
            bottom = max(bottom, table[i + 5])
        self.bitmap, self._table = bitmap, table
        self._dx = table[0::10].tolist()
        self.baseline, self.ysize = -top, bottom - top

    def _width(self, text: bytes) -> int:
        dx, x = self._dx, 0
        if len(text) < 65536:  # 16-bit advances can't overflow an int yet
            return max(0, sum([dx[c] for c in text]))
        for c in text:
            x += dx[c]
            if x > _INT_MAX:
                raise OverflowError("Width too large")
            if x < _INT_MIN:
                raise OverflowError("Width too small")
        return max(0, x)

    def getsize(self, text, /) -> tuple[int, int]:
        return self._width(_bytes(text)), self.ysize

    def getmask(self, text, mode="", /):
        if type(mode) is not str:
            parse((text, mode), "O|s:getmask", b"")
        raw = _bytes(text)
        src = self.bitmap
        im = type(src)(src.mode, (self._width(raw), self.ysize))
        status = lib.ti_font_text(
            src.buf.ptr, src.nbytes, src.xsize, src.ysize, self._table.buffer_info()[0], 2560, raw, len(raw),
            self.baseline, im.buf.ptr, im.nbytes, im.xsize, im.ysize, src.pixelsize)
        if status == MALFORMED:
            raise SystemError("getmask returned a result with an exception set") from ValueError("images do not match")
        check(status)
        return im


def new_font(bitmap, glyphdata, /) -> ImagingFont:
    return ImagingFont(bitmap, glyphdata)


def install(cls, module) -> None:
    module.ImagingFont = ImagingFont
    module.font = new_font
