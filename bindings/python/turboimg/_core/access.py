"""Single pixels and sequences of them: getpixel, putpixel, `load()[x, y]`, putdata, iteration.

One pixel never crosses into the engine. An image is read through a two-dimensional memoryview
indexed `[x, y]`, which does the bounds check, the negative positions and the unpacking in C.
Colours of several bands come out as one 32-bit word. The view is built on first use and kept on the
image until its buffer changes. Anything unusual (floats for coordinates, colours to clip, errors)
takes the slow path.
"""
from __future__ import annotations

import ctypes
import math
import struct
from array import array
from ctypes import c_char_p, c_ssize_t, c_void_p, py_object
from itertools import chain
from operator import index

from .buffers import Buffer, Lease
from .image import FLOAT32, I16, INT32, UINT8, by_connector
from .native import check, connector, lib
from .pointers import Pinned, PyBufferStruct
from .raw import find_packer

_view_of = ctypes.pythonapi.PyMemoryView_FromBuffer
_view_of.restype, _view_of.argtypes = py_object, (c_void_p,)
_FORMAT = {FLOAT32: b"f", I16: b"H"}
_BYTES = {1: b"B", 4: b"i"}
_CODES = {1: "B", 2: "BxxB", 3: "BBBx", 4: "BBBB"}
_pack = struct.Struct("BBBB").pack
_word = struct.Struct("<I").unpack


class Cells:
    """A view of one image's pixels, `grid[x, y]`. The image sets `grid` to None when it moves to
    another buffer, so a held Cells never reads old memory."""

    __slots__ = ("buf", "grid")

    def __init__(self, im):
        px = im.pixelsize
        self.buf = im.buf
        fmt = _FORMAT.get(im.type) or (b"I" if im.bands > 1 else _BYTES[px])
        shape = (c_ssize_t * 4)(im.xsize, im.ysize, px, im.linesize)
        at = ctypes.addressof(shape)
        view = PyBufferStruct(im.buf.ptr, None, im.nbytes, px, 0, 2, fmt, at, at + 16, None, None)
        self.grid = _view_of(ctypes.addressof(view))  # copies shape and strides


def cells(im) -> Cells:
    c = im.cells
    if c is None:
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
    x, y = _whole(xy[0]), _whole(xy[1])
    if -1 << 63 <= x < 1 << 63 and -1 << 63 <= y < 1 << 63:  # Pillow keeps the low 32 bits, sign included
        x, y = (x + (1 << 31) & 0xFFFFFFFF) - (1 << 31), (y + (1 << 31) & 0xFFFFFFFF) - (1 << 31)
    return x, y


def _read(im, x: int, y: int):
    x, y = _position(im, x, y)
    v = cells(im).grid[x, y]
    if im.bands > 1:
        return _SPLIT[im.bands](v)
    return v >> 8 | (v & 255) << 8 if im.mode == "I;16B" else v


def _write(im, x: int, y: int, ink: int) -> None:
    if im.buf.shares > 1:
        im.wptr()
    if im.type == I16:
        ink = (ink & 255) << 8 | ink >> 8 if im.mode == "I;16B" else ink
    elif im.pixelsize == 1:
        ink &= 255
    elif im.type == FLOAT32:
        ink = struct.unpack("<f", struct.pack("<I", ink))[0]
    elif im.bands == 1:
        ink = (ink + 2**31 & 0xFFFFFFFF) - 2**31
    cells(im).grid[x, y] = ink


# -- colours -----------------------------------------------------------------


def _c_int(v) -> int:
    v = index(v)
    if not -(2**63) <= v < 2**63:
        raise OverflowError("Python int too large to convert to C long")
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

    __slots__ = ("im", "readonly", "_cells")
    _bands = 0

    def __init__(self, im, readonly=0):
        self.im, self.readonly, self._cells = im, readonly, None

    def __getitem__(self, xy):
        im = self.im
        value = _read_at(im, xy)
        if im.bands == self._bands:
            self._cells = cells(im)
        return value

    def __setitem__(self, xy, color):
        if self.readonly:
            raise ValueError("image is readonly")
        im = self.im
        _write_at(im, xy, color)
        if im.bands == self._bands:
            self._cells = cells(im)


_slow_get, _slow_set = PixelAccess.__getitem__, PixelAccess.__setitem__
# In the classes below, whatever goes wrong on the quick path (no view yet, a position or a colour
# that isn't plain integers in range) is left for the slow one to do or to report.


class _OneBand(PixelAccess):
    __slots__ = ()
    _bands = 1

    def __getitem__(self, xy):
        try:
            return self._cells.grid[xy]
        except Exception:  # noqa: BLE001
            return _slow_get(self, xy)

    def __setitem__(self, xy, color):
        try:
            c = self._cells
            if c.buf.shares == 1 and not self.readonly:
                c.grid[xy] = color
                return
        except Exception:  # noqa: BLE001, S110
            pass
        _slow_set(self, xy, color)


class _TwoBands(PixelAccess):
    __slots__ = ()
    _bands = 2

    def __getitem__(self, xy):
        try:
            v = self._cells.grid[xy]
        except Exception:  # noqa: BLE001
            return _slow_get(self, xy)
        return v & 255, v >> 24

    def __setitem__(self, xy, color):
        try:
            c = self._cells
            if c.buf.shares == 1 and not self.readonly and color.__class__ is tuple:
                v, a = color
                (c.grid[xy],) = _word(_pack(v, v, v, a))
                return
        except Exception:  # noqa: BLE001, S110
            pass
        _slow_set(self, xy, color)


class _ThreeBands(PixelAccess):
    __slots__ = ()
    _bands = 3

    def __getitem__(self, xy):
        try:
            v = self._cells.grid[xy]
        except Exception:  # noqa: BLE001
            return _slow_get(self, xy)
        return v & 255, v >> 8 & 255, v >> 16 & 255

    def __setitem__(self, xy, color):
        try:
            c = self._cells
            if c.buf.shares == 1 and not self.readonly and color.__class__ is tuple:
                r, g, b = color
                (c.grid[xy],) = _word(_pack(r, g, b, 255))
                return
        except Exception:  # noqa: BLE001, S110
            pass
        _slow_set(self, xy, color)


class _FourBands(PixelAccess):
    __slots__ = ()
    _bands = 4

    def __getitem__(self, xy):
        try:
            v = self._cells.grid[xy]
        except Exception:  # noqa: BLE001
            return _slow_get(self, xy)
        return v & 255, v >> 8 & 255, v >> 16 & 255, v >> 24

    def __setitem__(self, xy, color):
        try:
            c = self._cells
            if c.buf.shares == 1 and not self.readonly and color.__class__ is tuple:
                (c.grid[xy],) = _word(_pack(*color))
                return
        except Exception:  # noqa: BLE001, S110
            pass
        _slow_set(self, xy, color)


_SPLIT = {
    2: lambda v: (v & 255, v >> 24),
    3: lambda v: (v & 255, v >> 8 & 255, v >> 16 & 255),
    4: lambda v: (v & 255, v >> 8 & 255, v >> 16 & 255, v >> 24),
}
_KINDS = {2: _TwoBands, 3: _ThreeBands, 4: _FourBands}


def _read_at(im, xy):
    return _read(im, *_xy(im, xy))


def _write_at(im, xy, color) -> None:
    x, y = _position(im, *_xy(im, xy))
    _write(im, x, y, getink(im, color))


def pixel_access(self, readonly=0) -> PixelAccess:
    readonly = index(readonly)
    if self.bands > 1:
        return _KINDS[self.bands](self, readonly)
    return (PixelAccess if self.mode == "I;16B" else _OneBand)(self, readonly)


def getpixel(self, *args):
    try:
        (xy,) = args
        v = self.cells.grid[xy]
        bands = self.bands
        if bands == 3:
            return v & 255, v >> 8 & 255, v >> 16 & 255
        if bands == 1:
            if self.mode != "I;16B":
                return v
        else:
            return _SPLIT[bands](v)
    except Exception:  # noqa: BLE001, S110
        pass
    if len(args) != 1:
        raise TypeError("argument 1 must be sequence of length 2")
    return _read(self, *_xy(self, args[0]))


def putpixel(self, xy, color) -> None:
    try:
        c = self.cells
        if c.buf.shares == 1:
            bands = self.bands
            if bands > 2 and color.__class__ is tuple:
                (c.grid[xy],) = _word(_pack(*color) if len(color) == 4 else _pack(*color, 255))
                return
            if bands == 2 and color.__class__ is tuple:
                v, a = color
                (c.grid[xy],) = _word(_pack(v, v, v, a))
                return
            if color.__class__ is int and self.mode != "I;16B":
                c.grid[xy] = color
                return
    except Exception:  # noqa: BLE001, S110
        pass
    if not _is_sequence(xy) or isinstance(xy, (str, bytes, bytearray)):
        raise TypeError(f"argument 1 must be 2-item tuple, not {type(xy).__name__}")
    if len(xy) != 2:
        raise TypeError(f"argument 1 must be {'tuple' if isinstance(xy, tuple) else 'sequence'} of length 2, not {len(xy)}")
    x, y = _position(self, _c_int(xy[0]), _c_int(xy[1]))
    _write(self, x, y, getink(self, color))


# -- many pixels -------------------------------------------------------------


def shared_view(im) -> memoryview:
    """The image's bytes, read-only, for as long as anyone holds the view. Writing to the image
    afterwards splits it off, so the view never changes."""
    n = im.nbytes
    if not im.buf.stable or n == 0:
        return memoryview(ctypes.string_at(im.buf.ptr, n))
    return _view(im.buf, Lease(im.buf))


def _view(buf: Buffer, keep) -> memoryview:
    """A buffer's bytes, read-only. `keep` lives as long as the view."""
    holder = (ctypes.c_ubyte * buf.nbytes).from_address(buf.ptr)
    holder.keep = keep
    return memoryview(holder).cast("B").toreadonly()


def shared_bytes(im) -> memoryview | None:
    """`shared_view`, if the image's memory is laid out just as `tobytes()` would write it (or, for
    `1`, a byte a pixel)."""
    if im.bands != 2 and im.bands != 3:
        return shared_view(im)
    found, w, h = find_packer(im.mode, im.mode), im.xsize, im.ysize
    row = w * im.bands
    if found is None or not row * h:
        return None
    # Packed into a pooled buffer: touching new memory costs more than the packing.
    buf = Buffer(row * h)
    check(lib.ti_pack(found[0], im.buf.ptr, im.nbytes, im.linesize, buf.ptr, buf.nbytes, row, w, h, 0))
    return _view(buf, buf)


def length(self) -> int:
    return self.xsize * self.ysize


def item(self, i: int):
    i = index(i)
    if i < 0:
        i += self.xsize * self.ysize
    w = self.xsize
    if w <= 0:
        raise IndexError("image index out of range")
    # C's division rounds towards zero, and `_read` counts negative positions from the far edge.
    y = abs(i) // w * (-1 if i < 0 else 1)
    return _read(self, i - y * w, y)


def iterate(self):
    view = shared_view(self)
    if connector is not None and not self.swapped:
        kind = self.bands if self.type == UINT8 else {I16: 5, INT32: 6, FLOAT32: 7}[self.type]
        return connector.Pixels(connector.look(view)[0], self.xsize * self.ysize, kind, view)
    if self.bands > 1:
        # `zip` builds the tuples about 1.5 times as fast as `struct.iter_unpack`.
        return zip(*(bytes(view[i::4]) for i in ((0, 3) if self.bands == 2 else range(self.bands))))
    if self.type == UINT8:
        return iter(view)
    if self.mode == "I;16B":
        values = array("H", bytes(view))
        values.byteswap()
        return iter(values)
    return iter(view.cast({INT32: "i", FLOAT32: "f", I16: "H"}[self.type]))


def _is_sequence(v) -> bool:
    # NumPy's scalars have `__getitem__` too, but C doesn't call them sequences.
    return type(v) in (list, tuple, bytes) or hasattr(type(v), "__getitem__") and bool(ctypes.pythonapi.PySequence_Check(ctypes.py_object(v)))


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
        # Not floats: Pillow adds an offset of 0.0, which makes a plain zero of -0.0.
        return array("i", seq) if im.type == INT32 else None
    except (TypeError, ValueError, OverflowError):
        return None


def _tuples(im, seq):
    """The same for a list of colour tuples that all have the same length."""
    bands = im.bands
    try:
        sizes = set(map(tuple.__len__, seq))
    except TypeError:  # not all tuples
        return None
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
    if connector is not None and plain and not self.swapped:
        kind = self.bands if self.type == UINT8 else {I16: 5, INT32: 6, FLOAT32: 7}[self.type]
        done = connector.store(seq, self.wptr(), len(seq), kind)
        if done == len(seq):
            return
    if self.type == UINT8 and self.bands > 1:
        ready = _tuples(self, seq)
        if ready is not None:
            _store(self, ready, len(seq))
            return
        _put_inks(self, seq)
        return
    if plain or self.pixelsize == 1:
        ready = _native_values(self, seq)
        if ready is not None:
            if not plain:
                table = bytearray(256)
                _put_doubles(0, scale, offset, array("d", range(256)), Pinned(table).ptr, 256)
                ready = ready.translate(table)
            _store(self, ready, len(seq))
            return
    failed = None
    try:
        values = array("d", seq)
    except Exception:  # noqa: BLE001
        values, failed = _numbers_until_error(seq)
    if values:
        _put_doubles(self.type | (self.mode == "I;16B") << 4, scale, offset, values, self.wptr(), self.nbytes)
    if failed is not None:
        raise failed


def _put_doubles(kind: int, scale: float, offset: float, values: array, to: int, room: int) -> None:
    address, n = values.buffer_info()
    check(lib.ti_put_numbers(kind, scale, offset, address, n * 8, to, room))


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
    module.shared_bytes = shared_bytes
    from . import foreign, palettes, paste, storage

    if connector is None:
        cls.pixel_access, cls.__len__ = pixel_access, length
    else:  # `Core` has them
        connector.access(_read_at, _write_at)
    cls.getpixel, cls.putpixel, cls.putdata = getpixel, putpixel, putdata
    cls.__getitem__, cls.__iter__ = item, iterate
    for part in (storage, palettes, paste, foreign):
        part.install(cls, module)
    by_connector("getpixel", "putpixel")
