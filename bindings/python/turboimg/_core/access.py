"""Single pixels and sequences of them: getpixel, putpixel, `load()[x, y]`, putdata, iteration.

One pixel never crosses into the engine. Single-band images are read through a two-dimensional
memoryview indexed `[x, y]`, which does the bounds check and the unpacking in C; the rest go
through `struct`. Those views are built on first use and kept on the image until its buffer
changes. Anything unusual (floats for coordinates, colours to clip, errors) takes the slow path.
"""
from __future__ import annotations

import ctypes
import math
import struct
from array import array
from ctypes import c_char_p, c_ssize_t, c_void_p, py_object
from itertools import chain
from operator import index

from .buffers import Lease
from .image import FLOAT32, I16, INT32, UINT8
from .native import check, lib
from .pointers import Pinned, PyBufferStruct

_view_of = ctypes.pythonapi.PyMemoryView_FromBuffer
_view_of.restype, _view_of.argtypes = py_object, (c_void_p,)
_FORMAT = {"1": b"B", "L": b"B", "P": b"B", "I": b"i", "F": b"f", "I;16": b"H", "I;16L": b"H", "I;16N": b"H"}
_CODES = {1: "B", 2: "BxxB", 3: "BBBx", 4: "BBBB"}
_READ = {k: struct.Struct(v).unpack_from for k, v in _CODES.items()}
_READ_BIG = struct.Struct(">H").unpack_from
_WRITE = struct.Struct("<I").pack_into


class Cells:
    """Views of one image's pixels. `grid[x, y]` works for one-band images; `flat` is the bytes."""

    __slots__ = ("buf", "grid", "flat")

    def __init__(self, im):
        self.buf = im.buf
        n = im.nbytes
        self.flat = memoryview((ctypes.c_char * n).from_address(im.buf.ptr)).cast("B")
        fmt = _FORMAT.get(im.mode)
        self.grid = None
        if fmt and n:
            px = im.pixelsize
            shape = (c_ssize_t * 4)(im.xsize, im.ysize, px, im.linesize)
            at = ctypes.addressof(shape)
            view = PyBufferStruct(im.buf.ptr, None, n, px, 0, 2, fmt, at, at + 16, None, None)
            self.grid = _view_of(ctypes.addressof(view))  # copies shape and strides


def cells(im) -> Cells:
    c = im.cells
    if c is None or c.buf is not im.buf:
        c = im.cells = Cells(im)
    return c


def _whole(v) -> int:
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v)
    try:
        v = v.__int__()
    except Exception:  # noqa: BLE001
        v = None
    if not isinstance(v, int):
        raise TypeError("an integer is required")
    return v


def _position(im, x: int, y: int) -> tuple[int, int]:
    if x < 0:
        x += im.xsize
    if y < 0:
        y += im.ysize
    if not (0 <= x < im.xsize and 0 <= y < im.ysize):
        raise IndexError("image index out of range")
    return x, y


def _xy(im, xy) -> tuple[int, int]:
    if not isinstance(xy, tuple) or len(xy) != 2:
        raise TypeError("argument must be sequence of length 2")
    return _whole(xy[0]), _whole(xy[1])


def _read(im, x: int, y: int):
    x, y = _position(im, x, y)
    c = cells(im)
    if c.grid is not None:
        return c.grid[x, y]
    if im.type == I16:
        return _READ_BIG(c.flat, y * im.linesize + x * 2)[0]
    return _READ[im.bands](c.flat, y * im.linesize + x * 4)


def _write(im, x: int, y: int, ink: int) -> None:
    if im.buf.shares > 1:
        im.wptr()
    flat = cells(im).flat
    at = y * im.linesize + x * im.pixelsize
    if im.pixelsize == 4:
        _WRITE(flat, at, ink)
    elif im.pixelsize == 1:
        flat[at] = ink & 255
    else:
        big = im.mode == "I;16B"
        flat[at + big], flat[at + 1 - big] = ink & 255, ink >> 8 & 255


# -- colours -----------------------------------------------------------------


def _c_int(v) -> int:
    v = index(v)
    if v > 2**31 - 1:
        raise OverflowError("signed integer is greater than maximum")
    if v < -(2**31):
        raise OverflowError("signed integer is less than minimum")
    return v


def _c_long(v) -> int:
    v = index(v)
    if not -(2**63) <= v < 2**63:
        raise OverflowError("int too big to convert")
    return v


def _clip8(v: int) -> int:
    return 0 if v <= 0 else v if v < 256 else 255


def _number(v) -> float:
    if isinstance(v, float):
        return v
    if hasattr(type(v), "__float__") or hasattr(type(v), "__index__"):
        return float(v)
    raise TypeError(f"must be real number, not {type(v).__name__}")


def _float_bits(v: float) -> int:
    try:
        return struct.unpack("<I", struct.pack("<f", v))[0]
    except OverflowError:
        return 0x7F800000 if v > 0 else 0xFF800000


def getink(im, color) -> int:
    """A colour as the four bytes of one pixel, lowest first in the result. Same rules and errors as
    `getink` in Pillow's `_imaging.c`. For `I;16B` the bytes are little-endian all the same."""
    size = len(color) if isinstance(color, tuple) else -1
    if size == 1:
        color = color[0]
    kind, bands = im.type, im.bands
    if kind == FLOAT32:
        return _float_bits(_number(color))
    if isinstance(color, int):
        r = _c_long(color)
        if kind == I16:
            return r & 0xFFFF
        return _clip8(r) if bands == 1 and kind == UINT8 else r & 0xFFFFFFFF
    if bands == 1:
        raise TypeError("color must be int or single-element tuple")
    if size == -1:
        raise TypeError("color must be int or tuple")
    a = 255
    if bands == 2:
        if size not in (1, 2):
            raise TypeError("color must be int, or tuple of one or two elements")
        if size == 1:
            raise SystemError("new style getargs format but argument is not a tuple")
        r, a = _c_long(color[0]), _c_int(color[1])
        g = b = ((r + 2**31) & 0xFFFFFFFF) - 2**31
    else:
        if size not in (3, 4):
            raise TypeError("color must be int, or tuple of one, three or four elements")
        r, g, b = _c_long(color[0]), _c_int(color[1]), _c_int(color[2])
        if size == 4:
            a = _c_int(color[3])
    return _clip8(r) | _clip8(g) << 8 | _clip8(b) << 16 | _clip8(a) << 24


# -- one pixel ---------------------------------------------------------------


class PixelAccess:
    """`im.load()[x, y]`. Every operation makes one, so building it must cost nothing."""

    __slots__ = ("im", "readonly", "_buf", "_grid")

    def __init__(self, im, readonly=0):
        self.im, self.readonly, self._buf = im, readonly, None

    def __getitem__(self, xy):
        im = self.im
        value = _read(im, *_xy(im, xy))
        self._bind(cells(im))
        return value

    def _bind(self, c) -> None:
        pass

    def __setitem__(self, xy, color):
        if self.readonly:
            raise ValueError("image is readonly")
        im = self.im
        x, y = _position(im, *_xy(im, xy))
        _write(im, x, y, getink(im, color))
        self._bind(cells(im))


_slow_get, _slow_set = PixelAccess.__getitem__, PixelAccess.__setitem__


class _OneBand(PixelAccess):
    __slots__ = ()

    def _bind(self, c) -> None:
        self._buf, self._grid = c.buf, c.grid

    def __getitem__(self, xy):
        if self._buf is self.im.buf:
            try:
                return self._grid[xy]
            except Exception:  # noqa: BLE001, S110 - the slow path says what's wrong
                pass
        return _slow_get(self, xy)

    def __setitem__(self, xy, color):
        buf = self._buf
        if buf is self.im.buf and buf.shares == 1 and not self.readonly:
            try:
                self._grid[xy] = color
                return
            except Exception:  # noqa: BLE001, S110
                pass
        _slow_set(self, xy, color)


class _FourByte(PixelAccess):
    __slots__ = ("_flat", "_w", "_h", "_line")
    _get = None

    def _bind(self, c) -> None:
        im = self.im
        self._buf, self._flat, self._w, self._h, self._line = c.buf, c.flat, im.xsize, im.ysize, im.linesize

    def __setitem__(self, xy, color):
        buf = self._buf
        if buf is self.im.buf and buf.shares == 1 and not self.readonly and xy.__class__ is color.__class__ is tuple:
            try:
                x, y = xy
                if 0 <= x < self._w and 0 <= y < self._h:
                    self._put(self._flat, y * self._line + x * 4, *color)
                    return
            except Exception:  # noqa: BLE001, S110
                pass
        _slow_set(self, xy, color)


def _reader(bands: int):
    get = _READ[bands]

    def __getitem__(self, xy):
        if self._buf is self.im.buf and xy.__class__ is tuple:
            try:
                x, y = xy
                if 0 <= x < self._w and 0 <= y < self._h:
                    return get(self._flat, y * self._line + x * 4)
            except Exception:  # noqa: BLE001, S110
                pass
        return _slow_get(self, xy)

    return __getitem__


def _put3(flat, at, r, g, b, a=255, _pack=struct.Struct("BBBB").pack_into):
    _pack(flat, at, r, g, b, a)


def _put2(flat, at, v, a, _pack=struct.Struct("BBBB").pack_into):
    _pack(flat, at, v, v, v, a)


_KINDS = {
    bands: type("PixelAccess", (_FourByte,), {"__slots__": (), "__getitem__": _reader(bands), "_put": staticmethod(put)})
    for bands, put in ((2, _put2), (3, _put3), (4, _put3))
}


def pixel_access(self, readonly=0) -> PixelAccess:
    if self.pixelsize == 4 and self.bands > 1:
        return _KINDS[self.bands](self, readonly)
    return (PixelAccess if self.mode == "I;16B" else _OneBand)(self, readonly)


def getpixel(self, *args):
    if len(args) != 1:
        raise TypeError("argument 1 must be sequence of length 2")
    xy = args[0]
    c = self.cells
    if c is not None and c.buf is self.buf and xy.__class__ is tuple:
        try:
            if c.grid is not None:
                return c.grid[xy]
            x, y = xy
            if 0 <= x < self.xsize and 0 <= y < self.ysize and self.pixelsize == 4:
                return _READ[self.bands](c.flat, y * self.linesize + x * 4)
        except Exception:  # noqa: BLE001, S110
            pass
    return _read(self, *_xy(self, xy))


def putpixel(self, xy, color) -> None:
    if not isinstance(xy, tuple) or len(xy) != 2:
        got = f"{len(xy)}" if isinstance(xy, tuple) else type(xy).__name__
        raise TypeError(f"argument 1 must be {'sequence of length 2' if isinstance(xy, tuple) else '2-item tuple'}, not {got}")
    x, y = _position(self, _c_int(xy[0]), _c_int(xy[1]))
    _write(self, x, y, getink(self, color))


# -- many pixels -------------------------------------------------------------


def shared_view(im) -> memoryview:
    """The image's bytes, read-only, for as long as anyone holds the view. Writing to the image
    afterwards splits it off, so the view never changes."""
    n = im.nbytes
    if not im.buf.stable or n == 0:
        return memoryview(ctypes.string_at(im.buf.ptr, n))
    holder = (ctypes.c_ubyte * n).from_address(im.buf.ptr)
    holder.lease = Lease(im.buf)
    return memoryview(holder).cast("B").toreadonly()


def length(self) -> int:
    return self.xsize * self.ysize


def item(self, i: int):
    i = index(i)
    if i < 0:
        i += self.xsize * self.ysize
    w = self.xsize
    if w <= 0 or i < 0:
        raise IndexError("image index out of range")
    return _read(self, i % w, i // w)


def iterate(self):
    view = shared_view(self)
    if self.type == UINT8:
        return iter(view) if self.pixelsize == 1 else struct.iter_unpack(_CODES[self.bands], view)
    if self.mode == "I;16B":
        values = array("H", bytes(view))
        values.byteswap()
        return iter(values)
    return iter(view.cast({INT32: "i", FLOAT32: "f", I16: "H"}[self.type]))


def _is_sequence(v) -> bool:
    return hasattr(type(v), "__getitem__") and not isinstance(v, dict)


def _store(im, data, n: int) -> None:
    """Writes `n` ready-made pixels from the top left."""
    if n:
        pin = Pinned(data)
        ctypes.memmove(im.wptr(), pin.ptr, n * im.pixelsize)


def _native_values(im, seq):
    """Pixels straight from a flat list of in-range numbers, or None. Takes only values that need no
    rounding or clipping, where every route gives the same answer."""
    try:
        if im.pixelsize == 1:
            return bytes(seq)
        if im.type == I16:
            values = array("H", seq)
            if im.mode == "I;16B":
                values.byteswap()
            return values
        return array("i" if im.type == INT32 else "f", seq)
    except (TypeError, ValueError, OverflowError):
        return None


def _tuples(im, seq):
    """The same for a list of colour tuples that all have the same length."""
    bands = im.bands
    kinds = set(map(type, seq))
    if kinds != {tuple}:
        return None
    sizes = set(map(len, seq))
    if sizes != {bands} and not (sizes == {4} and bands == 3):
        return None
    try:
        flat = bytes(list(chain.from_iterable(seq)))
    except (TypeError, ValueError):
        return None
    out = bytearray(b"\xff") * (len(seq) * 4)
    size = len(flat) // len(seq)
    if bands == 2:
        out[0::4] = out[1::4] = out[2::4] = flat[0::2]
        out[3::4] = flat[1::2]
    elif size == 4:
        return flat
    else:
        out[0::4], out[1::4], out[2::4] = flat[0::3], flat[1::3], flat[2::3]
    return out


def putdata(self, data, scale: float = 1.0, offset: float = 0.0) -> None:
    if not _is_sequence(data):
        raise TypeError("argument must be a sequence")
    scale, offset = _number(scale), _number(offset)
    room = self.xsize * self.ysize
    if self.pixelsize < 4 and isinstance(data, bytes):
        _put_string(self, data, scale, offset, room)
        return
    if len(data) > room:
        raise TypeError("too many data entries")
    seq = data if isinstance(data, (list, tuple)) else data.tolist() if type(data) in (array, memoryview) else list(data)
    if len(seq) > room:
        raise TypeError("too many data entries")
    if not seq:
        return
    plain = scale == 1.0 and offset == 0.0
    if self.type == UINT8 and self.bands > 1:
        ready = _tuples(self, seq)
        if ready is not None:
            _store(self, ready, len(seq))
            return
        _put_inks(self, seq)
        return
    ready = _native_values(self, seq) if plain else None
    if ready is not None:
        _store(self, ready, len(seq))
        return
    failed = None
    try:
        values = array("d", seq)
    except Exception:  # noqa: BLE001
        values, failed = _numbers_until_error(seq)
    if self.type != UINT8 and self.type != I16 and not plain or self.pixelsize < 4 and not plain:
        values = array("d", [v * scale + offset for v in values])
    if values:
        address, n = values.buffer_info()
        check(lib.ti_put_numbers(self.type | (self.mode == "I;16B") << 4, address, n * 8, self.wptr(), self.nbytes))
    if failed is not None:
        raise failed


def _numbers_until_error(seq):
    values = array("d")
    for v in seq:
        if _is_sequence(v):
            return values, TypeError("sequence must be flattened")
        try:
            values.append(_number(v))
        except Exception as e:  # noqa: BLE001
            return values, e
    return values, None


def _put_inks(im, seq) -> None:
    out = array("I")
    try:
        for v in seq:
            out.append(getink(im, v))
    finally:  # Pillow writes as it goes, so the pixels before a bad one stay written
        _store(im, out, len(out))


def _put_string(im, data: bytes, scale: float, offset: float, room: int) -> None:
    """Bytes go in a row at a time, `xsize` of them, even when a pixel takes two."""
    n, w = len(data), im.xsize
    if n > room:
        raise TypeError("too many data entries")
    if not n:
        return
    if scale != 1.0 or offset != 0.0:
        table = []
        for v in range(256):
            f = v * scale + offset
            table.append(_clip8(int(f)) if math.isfinite(f) and abs(f) < 2**31 else 0)
        data = data.translate(bytes(table))
    base = im.wptr()
    if im.pixelsize == 1:
        ctypes.memmove(base, data, n)
        return
    pin = Pinned(data)
    for y in range((n + w - 1) // w):
        ctypes.memmove(base + y * im.linesize, pin.ptr + y * w, min(w, n - y * w))


def install(cls, module) -> None:
    from . import foreign, palettes, paste, storage

    cls.pixel_access, cls.getpixel, cls.putpixel, cls.putdata = pixel_access, getpixel, putpixel, putdata
    cls.__len__, cls.__getitem__, cls.__iter__ = length, item, iterate
    for part in (storage, palettes, paste, foreign):
        part.install(cls, module)
