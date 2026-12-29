"""`core.draw`: one engine call per shape.

Tiny shapes dominate real drawing, so each method first tries a path that builds one packed struct
and makes one ctypes call. Whatever that path can't take goes through `_slow`, which reads the
arguments the way Pillow's C does and raises what it raises.
"""
from __future__ import annotations

import ctypes
import math
from functools import lru_cache
from marshal import dumps
from struct import Struct, error as struct_error

from . import font, path
from .cargs import parse
from .ink import getink
from .native import address, as_pointer, as_size, check, connector, quick
from .path import Outline, Path, failed, flatten, packed

# Drawing holds the GIL, as in Pillow: two threads drawing on one image never interleave.
_shape, _arc, _path, _list, _edges, _through = (
    quick(f"ti_draw_{n}") for n in ("shape", "arc", "path", "list", "edges", "stencil"))

_from_bytes = int.from_bytes
_pack = Struct("<4d4i").pack
_mask_pack = Struct("<QqqiIII").pack
_target = Struct("<QII").pack
_size_t, _pointer = as_size, as_pointer
_SIZES = [_size_t(n) for n in range(256)]
_ZERO = _SIZES[0]

_LINE, _RECT, _ELLIPSE, _ARC, _CHORD, _PIE, _LINES, _POINTS, _POLYGON = range(9)
_EXACT = 256
_NEED_EXACT, _X_ORDER, _Y_ORDER = 2, -20, -21

_MISSING = object()
_BAD = (TypeError, ValueError, OverflowError, struct_error)

def _image(x, n: int):
    if type(x).__name__ != "ImagingCore":
        raise TypeError(f"argument {n} must be ImagingCore, not {'None' if x is None else type(x).__name__}")
    return x


def _pixel_kind(im, blend) -> int:
    if im.pixelsize == 4:
        return 4 if blend else 3
    if im.pixelsize == 2:
        return 2 if im.mode == "I;16B" else 1
    return 0


class ImagingDraw(object if connector is None else connector.Pen):
    __slots__ = ("im", "blend", "_buf", "_px", "_len", "_on")

    def __init__(self, im, blend=0):
        self.im, self.blend = im, blend
        self._buf = None

    def _attach(self) -> None:
        """Finds the image's memory. Splits it from any copy that shares it, as every write must."""
        im = self.im
        self._px = _pointer(im.wptr())
        self._len = _size_t(im.nbytes)
        self._on = _target(im.xsize | im.ysize << 32, _pixel_kind(im, self.blend), 0)
        self._buf = im.buf
        if connector is not None:
            self.aim(im, im.buf.ptr, im.nbytes, im.xsize, im.ysize, _pixel_kind(im, self.blend))

    def _failed(self, status: int) -> None:
        if status == _X_ORDER:
            raise ValueError("x1 must be greater than or equal to x0")
        if status == _Y_ORDER:
            raise ValueError("y1 must be greater than or equal to y0")
        check(status)

    def draw_ink(self, color, /) -> int:
        if type(color) is tuple and len(color) == 3 and self.im.pixelsize == 4 and self.im.bands > 2:
            try:
                return _from_bytes(bytes(color), "little") - 0x1000000
            except _BAD:
                pass
        return getink(color, self.im)

    # -- shapes between two points -----------------------------------------------
    def _two(self, what: int, xy, ink, fill, width) -> None:
        kind = type(xy)
        if kind is list or kind is tuple:
            try:
                if len(xy) == 2:
                    a, b = xy
                    if type(a) is not tuple or type(b) is not tuple:
                        return self._two_slow(what, xy, ink, fill, width)
                    x0, y0 = a
                    x1, y1 = b
                else:
                    x0, y0, x1, y1 = xy
                s = _pack(x0, y0, x1, y1, ink, width, fill, what)
            except _BAD:
                return self._two_slow(what, xy, ink, fill, width)
            buf = self._buf
            if buf is not self.im.buf or buf.shares != 1:
                self._attach()
            status = _shape(self._px, self._len, self._on, s)
            if status == 1:
                return None
            if status != _NEED_EXACT:
                return self._failed(status)
        return self._two_slow(what, xy, ink, fill, width)

    def _two_slow(self, what: int, xy, ink, fill, width) -> None:
        _, ink, fill, width = parse((xy, ink, fill, width), "Oi|ii")
        self._exact(_shape, what, xy, ink, fill, width)

    def _exact(self, call, what: int, xy, ink: int, fill: int, width: int, *more) -> None:
        """A shape in a box, its corners read the way C reads them."""
        c, pending = flatten(xy)
        if len(c) != 4:
            raise TypeError("coordinate list must contain exactly 2 coordinates")
        self._attach()
        status = call(self._px, self._len, self._on, _pack(*c, ink, width, fill, what | _EXACT), *more)
        if status != 1:
            self._failed(status)
        if pending is not None:
            raise failed(pending)

    def draw_rectangle(self, xy, ink, fill=0, width=0, /) -> None:
        self._two(_RECT, xy, ink, fill, width)

    def draw_ellipse(self, xy, ink, fill=0, width=0, /) -> None:
        self._two(_ELLIPSE, xy, ink, fill, width)

    # -- coordinate lists ----------------------------------------------------------
    def _points(self, what: int, xy, ink, fill, width) -> bool:
        """The quick way for `_LINES`, `_POINTS` and `_POLYGON`. False if it can't take these."""
        kind = type(xy)
        if (kind is not list and kind is not tuple) or not xy:
            return False
        try:
            s = _pack(0.0, 0.0, 0.0, 0.0, ink, width, fill, what)
            data = dumps(xy, 2)
        except _BAD:
            return False
        buf = self._buf
        if buf is not self.im.buf or buf.shares != 1:
            self._attach()
        n = len(data)
        status = _list(self._px, self._len, self._on, s, data, _SIZES[n] if n < 256 else _size_t(n))
        if status == _NEED_EXACT:
            data = packed(xy)
            if data is None or (what == _POLYGON and len(data) < 32):
                return False
            status = _path(self._px, self._len, self._on, s, data, _size_t(len(data) // 8), None, _ZERO)
            if status == _NEED_EXACT:
                return False
        if status != 1:
            self._failed(status)
        return True

    def _points_exact(self, what: int, xy, ink: int, fill: int, width: int, mask=None) -> None:
        c, pending = (xy._xy, None) if type(xy) is Path else flatten(xy)
        if what == _POLYGON and len(c) < 4:
            raise TypeError("coordinate list must contain at least 2 coordinates")
        if c:
            self._attach()
            s = _pack(0, 0, 0, 0, ink, width, fill, what | _EXACT)
            m, mn = (None, _ZERO) if mask is None else (_pointer(mask.buf.ptr), _size_t(mask.nbytes))
            check(_path(self._px, self._len, self._on, s, _pointer(c.buffer_info()[0]), _size_t(len(c)), m, mn))
        if pending is not None:
            raise failed(pending)

    def draw_lines(self, xy, ink, width, /) -> None:
        kind = type(xy)
        n = len(xy) if kind is tuple or kind is list else 0
        if n == 4 or (n == 2 and type(xy[0]) is tuple is type(xy[1]) and len(xy[0]) == 2):
            try:
                if n == 4:
                    s = _pack(*xy, ink, width, 0, _LINE)
                else:
                    s = _pack(*xy[0], *xy[1], ink, width, 0, _LINE)
            except _BAD:
                pass  # four pairs, most likely
            else:
                buf = self._buf
                if buf is not self.im.buf or buf.shares != 1:
                    self._attach()
                status = _shape(self._px, self._len, self._on, s)
                if status == 1:
                    return
                if status != _NEED_EXACT:
                    self._failed(status)
        if not self._points(_LINES, xy, ink, 0, width):
            _, ink, width = parse((xy, ink, width), "Oii")
            self._points_exact(_LINES, xy, ink, 0, width)

    def draw_points(self, xy, ink, /) -> None:
        if type(xy) is tuple and len(xy) == 2:
            try:
                s = _pack(*xy, 0.0, 0.0, ink, 0, 0, _POINTS)
            except _BAD:
                pass  # two points
            else:
                buf = self._buf
                if buf is not self.im.buf or buf.shares != 1:
                    self._attach()
                if _shape(self._px, self._len, self._on, s) == 1:
                    return
        if not self._points(_POINTS, xy, ink, 0, 0):
            self._points_exact(_POINTS, xy, parse((xy, ink), "Oi")[1], 0, 0)

    def draw_polygon(self, xy, ink, fill=0, width=0, mask=_MISSING, /) -> None:
        if mask is _MISSING:
            if self._points(_POLYGON, xy, ink, fill, width):
                return
            mask = None
        else:
            _image(mask, 5)
        _, ink, fill, width = parse((xy, ink, fill, width), "Oi|ii")
        if mask is not None and (mask.pixelsize != 1 or mask.size != self.im.size):
            raise ValueError("images do not match")
        self._points_exact(_POLYGON, xy, ink, fill, width, mask)

    def draw_outline(self, outline, ink, fill=0, /) -> None:
        if type(outline) is not Outline:
            raise TypeError("expected outline object")
        _, ink, fill = parse((outline, ink, fill), "Oi|i")
        sides = outline.sides
        if not sides:
            return
        self._attach()
        s = _pack(0, 0, 0, 0, ink, 0, 0, _EXACT)
        check(_edges(self._px, self._len, self._on, s, _pointer(sides.buffer_info()[0]), _size_t(len(sides))))

    # -- arcs ------------------------------------------------------------------------
    def _curve(self, what: int, xy, start, end, ink, fill, width) -> bool:
        """The quick way for arcs, chords and pies. False if it can't take these."""
        kind = type(xy)
        if kind is not list and kind is not tuple:
            return False
        try:
            turns = _angles(start, end)
            x0, y0, x1, y1 = xy if len(xy) != 2 else (*_pair(xy[0]), *_pair(xy[1]))
            s = _pack(x0, y0, x1, y1, ink, width, fill, what)
        except _BAD:
            return False
        buf = self._buf
        if buf is not self.im.buf or buf.shares != 1:
            self._attach()
        status = _arc(self._px, self._len, self._on, s, turns, _TURNS)
        if status == _NEED_EXACT:
            return False
        if status != 1:
            self._failed(status)
        return True

    def _sector(self, what: int, xy, start, end, ink, fill, width) -> None:
        if not self._curve(what, xy, start, end, ink, fill, width):
            _, start, end, ink, fill, width = parse((xy, start, end, ink, fill, width), "Offii|i")
            self._exact(_arc, what, xy, ink, fill, width, _angles(start, end), _TURNS)

    def draw_arc(self, xy, start, end, ink, width=0, /) -> None:
        if not self._curve(_ARC, xy, start, end, ink, 0, width):
            _, start, end, ink, width = parse((xy, start, end, ink, width), "Offi|i")
            self._exact(_arc, _ARC, xy, ink, 0, width, _angles(start, end), _TURNS)

    def draw_chord(self, xy, start, end, ink, fill, width=0, /) -> None:
        self._sector(_CHORD, xy, start, end, ink, fill, width)

    def draw_pieslice(self, xy, start, end, ink, fill, width=0, /) -> None:
        self._sector(_PIE, xy, start, end, ink, fill, width)

    # -- masks -------------------------------------------------------------------------
    def draw_bitmap(self, xy, bitmap, ink, /) -> None:
        _image(bitmap, 2)
        if type(ink) is not int or not -0x80000000 <= ink <= 0x7FFFFFFF:
            ink = parse((xy, bitmap, ink), "OOi")[2]
        pending = None
        try:
            x, y = xy
            if type(xy) not in (list, tuple) or not {type(x), type(y)} <= _NUMBERS:
                raise TypeError
            x, y = int(x), int(y)
            if not (-_WHOLE < x < _WHOLE and -_WHOLE < y < _WHOLE):
                raise ValueError
        except _BAD:
            c, pending = flatten(xy)
            if len(c) != 2:
                raise TypeError("coordinate list must contain exactly 1 coordinate") from None
            x, y = path._c_int(c[0]), path._c_int(c[1])
        self._stencil(ink, bitmap, x, y)
        if pending is not None:
            raise failed(pending)

    def _stencil(self, ink: int, mask, x: int, y: int) -> None:
        """Pillow's `ImagingFill2` with a mask whose top left corner is at `(x, y)`."""
        im = self.im
        w, h = mask.xsize, mask.ysize
        if x >= im.xsize or y >= im.ysize or x + w <= 0 or y + h <= 0 or not w or not h:
            return
        kind = _MASKS.get(mask.mode)
        if kind is None:
            raise ValueError("bad transparency mask")
        s = _mask_pack(w | h << 32, x, y, ink, kind, im.mode in _OPACITY, 0)
        if self._buf is not im.buf or im.buf.shares != 1:
            self._attach()
        check(_through(self._px, self._len, self._on, s, _pointer(mask.buf.ptr), _size_t(mask.nbytes)))


if connector is not None:  # `Pen` has these for plain arguments, and calls ours for the rest
    connector.pens(address("ti_draw_shape"), address("ti_draw_path"))
    for _name in ("draw_ink", "draw_rectangle", "draw_ellipse", "draw_lines", "draw_points", "draw_polygon"):
        setattr(ImagingDraw, "py_" + _name, ImagingDraw.__dict__[_name])
        delattr(ImagingDraw, _name)

_WHOLE = 1 << 24
_NUMBERS = {int, float}
_TURNS = _size_t(24)
_MASKS = {"1": 0, "L": 1, "RGBA": 2, "RGBa": 3}
_OPACITY = frozenset(("RGBa", "RGBA", "La", "LA", "PA"))


def _pair(p):
    if type(p) is not tuple:
        raise TypeError
    x, y = p
    return x, y


def _single(v: float) -> float:
    return ctypes.c_float(v).value


def _mod(x: float, y: float) -> float:
    return math.fmod(x, y) if math.isfinite(x) else math.nan


def _normalized(al: float, ar: float) -> tuple[float, float]:
    """`normalize_angles`: 0 <= al < 360 and al <= ar <= al + 360, rounded to `float` where C does."""
    if _single(ar - al) >= 360:
        return 0.0, 360.0
    al = _single(_mod(360 - _mod(-al, 360) if al < 0 else al, 360))
    turn = 360 - _mod(_single(al - ar), 360) if ar < al else _single(ar - al)
    return al, _single(al + _mod(turn, 360))


def _trig(al: float, ar: float) -> tuple[float, ...]:
    if not (math.isfinite(al) and math.isfinite(ar)):
        return (math.nan,) * 8
    a, b, sin, cos = al * math.pi, ar * math.pi, math.sin, math.cos
    return al, ar, sin(a / 180.0), cos(a / 180.0), sin(a / 90.0), sin(b / 180.0), cos(b / 180.0), sin(b / 90.0)


@lru_cache(maxsize=1024)
def _angles(start, end) -> bytes:
    """The three angle sets `ti_draw_arc` takes. The sines come from Python because it calls the same
    libm as Pillow; the engine's own differ in the last bit, which can move an edge by a pixel."""
    start, end = parse((start, end), "ff")
    al, ar = _normalized(start, end)
    return Struct("<24d").pack(
        *_trig(al, ar), *_trig(*_normalized(al, ar)), *_trig(*_normalized(_single(90 - ar), _single(90 - al))))


def draw(im, blend=0, /) -> ImagingDraw:
    _image(im, 1)
    if blend.__class__ is not int or not -0x80000000 <= blend <= 0x7FFFFFFF:
        blend = parse((blend,), "i")[0]
    return ImagingDraw(im, blend)


def install(cls, module) -> None:
    module.ImagingDraw = ImagingDraw
    module.draw = draw
    path.install(cls, module)
    font.install(cls, module)
