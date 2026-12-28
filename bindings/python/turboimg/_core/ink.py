"""Pillow's `getink`: turns a color argument into the four bytes a fill writes."""
from __future__ import annotations

import struct

from .cargs import parse

_signed = struct.Struct("<i").unpack
_from_bytes = int.from_bytes
_f32 = struct.Struct("<f")
UINT8, INT32, FLOAT32, I16 = 0, 1, 2, 3


def _clip8(v: int) -> int:
    return 0 if v <= 0 else v if v < 256 else 255


def _wrap32(v: int) -> int:
    return ((v + 0x80000000) & 0xFFFFFFFF) - 0x80000000


def getink(color, im) -> int:
    """The ink for `color` on image `im`, as a signed 32-bit int whose little-endian bytes are what
    Pillow puts in its ink buffer. One-band images use the first byte, `I;16*` the first two (low
    byte first, whatever the mode's byte order), and `F` holds a float32."""
    kind, bands = im.type, im.bands
    cls = type(color)
    if kind == UINT8 and bands > 1:
        if cls is tuple:
            n = len(color)
            if (n == 3 or n == 4) and bands > 2:
                try:
                    if n == 3:
                        return _from_bytes(bytes(color), "little") - 0x1000000
                    return _signed(bytes(color))[0]
                except (TypeError, ValueError):
                    pass  # out of range, or an error the slow path will word
        elif cls is int and -0x80000000 <= color <= 0x7FFFFFFF:
            return color
    elif cls is int and kind != FLOAT32 and 0 <= color <= 255:
        return color
    return _getink(color, kind, bands)


def _getink(color, kind: int, bands: int) -> int:
    size = len(color) if isinstance(color, tuple) else -1
    if size == 1:
        color = color[0]
    if kind == FLOAT32:
        return _float_ink(color)
    r = None
    if isinstance(color, int):
        r = int(color)
        if not -(2**63) <= r < 2**63:
            parse((color,), "L")  # raises OverflowError
    elif bands == 1:
        raise TypeError("color must be int or single-element tuple")
    elif size == -1:
        raise TypeError("color must be int or tuple")
    if kind == INT32:
        return _wrap32(r)
    if kind == I16:
        return r & 0xFFFF
    if bands == 1:
        return _clip8(r)
    if r is not None:
        return _wrap32(r)  # ABGR, as old code packs it
    if bands == 2:
        if size not in (1, 2):
            raise TypeError("color must be int, or tuple of one or two elements")
        r, a = parse(color, "L|i", 255)
        g = b = r
    else:
        if size not in (3, 4):
            raise TypeError("color must be int, or tuple of one, three or four elements")
        r, g, b, a = parse(color, "Lii|i", 255)
    # `g`, `b` and `a` are C ints, and `r` stands in for them on two-band images.
    return _signed(bytes((_clip8(r), _clip8(_wrap32(g)), _clip8(_wrap32(b)), _clip8(a))))[0]


def _float_ink(color) -> int:
    v = parse((color,), "d")[0]
    try:
        return _signed(_f32.pack(v))[0]
    except OverflowError:  # C rounds to infinity
        return _signed(_f32.pack(float("inf") if v > 0 else float("-inf")))[0]
