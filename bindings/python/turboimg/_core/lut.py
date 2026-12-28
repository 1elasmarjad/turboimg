"""point, point_transform and color_lut_3d, plus the table lookups that conversions share."""
from __future__ import annotations

import array
import ctypes
import operator
import struct

from . import plan as planner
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
    values = [operator.index(v) for v in seq]
    if values and not -(2**63) <= min(values) <= max(values) < 2**63:
        raise OverflowError("Python int too large to convert to C long")
    return [((v + 2**31) & 0xFFFFFFFF) - 2**31 for v in values]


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
    seq = list(seq)
    try:
        return array.array("f", struct.pack(f"{length}f", *seq))
    except (struct.error, OverflowError):  # numbers too big for a float become infinite
        pass
    try:
        return array.array("f", seq)
    except TypeError:
        return array.array("f", [_real(v) for v in seq])


def _real(v) -> float:
    if isinstance(v, (str, bytes)):
        raise TypeError(f"must be real number, not {type(v).__name__}")
    return float(v)


def _packed(planar: bytes) -> bytes:
    """Four tables of 256 as one table of 256 pixels."""
    out = bytearray(1024)
    for i in range(4):
        out[i::4] = planar[i * 256:i * 256 + 256]
    return bytes(out)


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
    if known and self.pixelsize == 4 and self.type == UINT8 and self.bands > 2:
        # Pillow packs the table for a one-band source here, then reads it one band at a time.
        table = _packed(_bands_table(self, table))[:self.bands * 256]
    if self.type == UINT8 and self.mode == target and table == _IDENTITY * self.bands:
        return self.copy()
    if self.type == UINT8 and self.pixelsize == MODES[target][2]:
        out = planner.look_up(self, table * 4 if self.pixelsize == 1 else _bands_table(self, table), target)
        if out is not None:
            if self.palette is not None and target in ("L", "LA", "P", "PA"):
                out.palette = self.palette.copy()
            return out
    out = self.like(target)
    if self.palette is not None and target in ("L", "LA", "P", "PA"):
        out.palette = self.palette.copy()
    if self.type == INT32:
        return _apply(6, self, out, table)
    if self.pixelsize == 4:
        return _apply(5, self, out, _bands_table(self, table))
    if out.pixelsize == 1:
        return _apply(0, self, out, table)
    if out.type == UINT8:
        table = _packed(_bands_table(out, table))
    return _apply(1, self, out, table)


def point_transform(self, scale=1.0, offset=0.0, /):
    scale, offset = _real(scale), _real(offset)
    kind = {"I": 0, "F": 1, "I;16": 2}.get(self.mode)
    if kind is None:
        raise ValueError("image has wrong mode")
    out = self.like()
    check(lib.ti_point_transform(kind, self.rptr, self.nbytes, self.xsize * self.ysize, out.wptr(), out.nbytes, scale, offset))
    return out


_WRONG_TABLE = "The table should have table_channels * size1D * size2D * size3D float items."


# The last table that came as a list, and its floats. Applying one look to many images is common, and
# comparing two lists of the same objects takes a tenth of the time of converting one.
_last: tuple[list, array.array] = ([], array.array("f"))


def _table(table, length: int):
    """The table's address, its byte length, the size of one float and an owner to keep alive."""
    global _last
    try:
        view = memoryview(table)
        if view.ndim == 1 and view.shape[0] == length and view.format in ("e", "f", "d") and view.contiguous:
            owner = (ctypes.c_char * view.nbytes).from_buffer(view) if not view.readonly else view.tobytes()
            return owner, view.nbytes, view.itemsize
    except TypeError:
        pass
    seen, owner = _last
    if type(table) is not list or len(seen) != length or table != seen:
        owner = _floats(table, length, _WRONG_TABLE)
        if type(table) is list:
            _last = table.copy(), owner
    return owner.buffer_info()[0], length * 4, 4, owner


def color_lut_3d(self, mode, filter, channels, size, table, /):  # noqa: A002
    if not isinstance(mode, str):
        raise TypeError(f"color_lut_3d() argument 1 must be str, not {type(mode).__name__}")
    filter, channels = operator.index(filter), operator.index(channels)
    s1, s2, s3 = (operator.index(v) for v in size)
    if filter != 2:
        raise ValueError("Only LINEAR filter is supported.")
    if not 1 <= channels <= 4:
        raise ValueError("table_channels should be from 1 to 4")
    if not all(2 <= v <= 65 for v in (s1, s2, s3)):
        raise ValueError("Table size in any dimension should be from 2 to 65")
    data = _table(table, channels * s1 * s2 * s3)
    out = self.like(mode)
    if channels < 3:
        raise ValueError("table_channels should be 3 or 4")
    if self.type != UINT8 or out.type != UINT8 or self.bands < 3 or out.bands < channels or out.bands > max(channels, self.bands):
        raise ValueError("image has wrong mode")
    check(lib.ti_lut3d(self.rptr, self.nbytes, self.xsize * self.ysize, out.wptr(), out.nbytes, *data[:3], channels, s1, s2, s3))
    return out


def install(cls) -> None:
    for f in (point, point_transform, color_lut_3d):
        setattr(cls, f.__name__, f)
