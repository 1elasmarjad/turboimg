"""point, point_transform and color_lut_3d, plus the table lookups that conversions share."""
from __future__ import annotations

import array
import ctypes
import operator

from .image import INT32, MODES, UINT8, ImagingCore
from .native import check, lib

_IDENTITY = bytes(range(256))
_lut = lib.ti_lut


def _apply(kind: int, im: ImagingCore, out: ImagingCore, table) -> ImagingCore:
    size = len(table) if isinstance(table, bytes) else ctypes.sizeof(table) if not isinstance(table, int) else 1024
    check(_lut(kind, im.rptr, im.nbytes, im.xsize * im.ysize, out.wptr(), out.nbytes, table, size))
    return out


def narrow(im: ImagingCore, out: ImagingCore, table) -> ImagingCore:
    """One byte out per pixel, looked up by the pixel's first byte."""
    return _apply(0 if im.pixelsize == 1 else 2, im, out, table)


def wide(im: ImagingCore, out: ImagingCore, table, keep_alpha: bool = False) -> ImagingCore:
    """Four bytes out per pixel. `table` has 1024 bytes, or is the address of that many."""
    kind = 1 if im.pixelsize == 1 else 4 if keep_alpha else 3
    return _apply(kind, im, out, table)


def _ints(seq, length: int) -> list[int]:
    if not hasattr(type(seq), "__getitem__") or isinstance(seq, dict):
        raise TypeError("argument must be a sequence")
    if len(seq) != length:
        raise ValueError("wrong number of lut entries")
    return [((operator.index(v) + 2**31) & 0xFFFFFFFF) - 2**31 for v in seq]


def _clipped(seq, length: int) -> bytes:
    """`length` table entries as bytes, clipped to 0..255."""
    if isinstance(seq, (list, tuple, bytes, bytearray)) and len(seq) == length:
        try:
            return bytes(seq)
        except (ValueError, TypeError):
            pass  # out of range or not integers: take the slow, exact way
    return bytes([0 if v < 0 else 255 if v > 255 else v for v in _ints(seq, length)])


def _floats(seq, length: int, message: str):
    if not hasattr(type(seq), "__getitem__") or isinstance(seq, dict):
        raise TypeError("argument must be a sequence")
    if len(seq) != length:
        raise ValueError(message)
    try:
        return array.array("f", seq)
    except TypeError:
        return array.array("f", [_real(v) for v in seq])


def _real(v) -> float:
    if isinstance(v, (str, bytes)):
        raise TypeError(f"must be real number, not {type(v).__name__}")
    return float(v)


def _bands_table(im: ImagingCore, planar: bytes) -> bytes:
    """Four tables of 256, one per stored byte. Padding stays opaque and grey stays in all three bands."""
    if im.bands == 2:
        return planar[:256] * 3 + planar[256:]
    return planar + b"\xff" * 256 if im.bands == 3 else planar


def point(self, lut, mode, /):
    if mode is not None and not isinstance(mode, str):
        raise TypeError(f"argument 2 must be str or None, not {type(mode).__name__}")
    known = mode if mode in MODES else None
    target = known or self.mode
    if known == "F":
        table = _floats(lut, 256, "wrong number of lut entries").tobytes()
    elif self.mode == "I" and known == "L":
        table = _clipped(lut, 65536)
    elif known == "I":
        table = array.array("i", _ints(lut, 256)).tobytes()
    else:
        table = _clipped(lut, 256 * (MODES[known][1] if known else self.bands))
    if self.type == UINT8:
        if self.mode != target and self.pixelsize != 1 or MODES[target][2] == 2:
            raise ValueError("point operation not supported for this mode")
    elif self.type != INT32 or target != "L":
        raise ValueError("point operation not supported for this mode")
    if self.type == UINT8 and self.mode == target and table == _IDENTITY * self.bands:
        return self.copy()
    out = self.like(target)
    if self.palette is not None:
        out.palette = self.palette.copy()
    if self.type == INT32:
        return _apply(6, self, out, table)
    if self.pixelsize == 4:
        return _apply(5, self, out, _bands_table(self, table))
    if out.pixelsize == 1:
        return _apply(0, self, out, table)
    if out.type == UINT8:
        planes = _bands_table(out, table)
        packed = bytearray(1024)
        for i in range(4):
            packed[i::4] = planes[i * 256:i * 256 + 256]
        table = bytes(packed)
    return _apply(1, self, out, table)


def point_transform(self, scale=1.0, offset=0.0, /):
    scale, offset = _real(scale), _real(offset)
    kind = {"I": 0, "F": 1, "I;16": 2}.get(self.mode)
    if kind is None:
        raise ValueError("image has wrong mode")
    out = self.like()
    check(lib.ti_point_transform(kind, self.rptr, self.nbytes, self.xsize * self.ysize, out.wptr(), out.nbytes, scale, offset))
    return out


def install(cls) -> None:
    for f in (point, point_transform):
        setattr(cls, f.__name__, f)
