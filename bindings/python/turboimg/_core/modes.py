"""Pillow's image modes and the palette that comes with `P` and `PA`."""
from __future__ import annotations

import ctypes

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
