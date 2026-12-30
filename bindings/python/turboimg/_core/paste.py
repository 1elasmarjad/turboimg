"""paste, fill, crop, expand, offset, and everything that works on whole bands."""
from __future__ import annotations

from operator import index

from . import plan as planner
from . import plancolor, view
from .access import getink
from .buffers import Buffer
from .image import I16, MODES, UINT8, ImagingCore, by_connector
from .native import address, check, connector, lib

# Kinds from `core/ops/blend.blood`.
_COPY, _BITS, _L, _ALPHA, _PREMULTIPLIED, _L_OVER_ALPHA = range(6)
_IMAGE_MASKS = {"1": _BITS, "L": _L, "LA": _ALPHA, "RGBA": _ALPHA, "RGBa": _PREMULTIPLIED}
_FILL_MASKS = {"1": _BITS, "L": _L, "RGBA": _ALPHA, "RGBa": _PREMULTIPLIED}
_HAS_ALPHA = {"RGBa", "RGBA", "La", "LA", "PA"}


def _box(box) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = box
    return index(x0), index(y0), index(x1), index(y1)


def paste(self, source, box, mask=None) -> None:
    """Pastes an image, or fills with a colour, inside `box`, through an optional mask."""
    x0, y0, x1, y1 = _box(box)
    w, h = x1 - x0, y1 - y0
    image = isinstance(source, ImagingCore)
    if image:
        if (w, h) != source.size or source.pixelsize != self.pixelsize:
            raise ValueError("images do not match")
    else:
        ink = getink(self, source)
    if mask is not None:
        if not isinstance(mask, ImagingCore):
            raise TypeError(f"argument 3 must be ImagingCore, not {type(mask).__name__}")
        if (w, h) != mask.size:
            raise ValueError("images do not match")
    # Clip to the image. (sx, sy) is where the clipped box starts in the source and mask.
    sx, sy = max(0, -x0), max(0, -y0)
    x, y = max(0, x0), max(0, y0)
    w, h = min(w - sx, self.xsize - x), min(h - sy, self.ysize - y)
    if w <= 0 or h <= 0:
        return
    kind = _COPY
    if mask is not None:
        kind = (_IMAGE_MASKS if image else _FILL_MASKS).get(mask.mode)
        if kind is None:
            raise ValueError("bad transparency mask")
    whole = kind == _COPY and (w, h) == self.size
    if not image:
        _fill_box(self, ink, kind, mask, x, y, sx, sy, w, h, whole)
    elif whole and source.size == self.size and source.buf.stable:
        self.adopt(source.buf)
    else:
        _paste_box(self, source, kind, mask, x, y, sx, sy, w, h)


def _strips(gap: int, length: int):
    """Cuts a self-paste so that no strip reads what it writes."""
    return ((at, min(gap, length - at)) for at in range(0, length, gap))


def _held(im, held, x: int, y: int, w: int, h: int, px: int):
    """(address, stride) of a rectangle to read. If its image is the one being written, that's a copy."""
    if im is not held:
        ptr, _, line, lease = view.window(im)
        return lease, ptr + y * line + x * px, line
    line = im.linesize
    ptr = im.buf.ptr + y * line + x * px
    copy = Buffer(w * px * h)
    check(lib.ti_paste(_COPY, 1, ptr, (h - 1) * line + w * px, line, None, 0, 0, copy.ptr, copy.nbytes, w * px, w * px, h))
    return copy, copy.ptr, w * px


def _paste_box(im, source, kind, mask, x, y, sx, sy, w, h) -> None:
    if kind != _COPY and (source is im or mask is im):
        # Pillow's loops read pixels they have already written here. Where that shows, go in strips
        # just as wide as the shift.
        if y == sy and x > sx and w > x - sx:
            for at, n in _strips(x - sx, w):
                _paste_box(im, source, kind, mask, x + at, y, sx + at, sy, n, h)
            return
        if mask is im and source is not im and y > sy and h > y - sy:
            for at, n in _strips(y - sy, h):
                _paste_box(im, source, kind, mask, x, y + at, sx, sy + at, w, n)
            return
    px = im.pixelsize
    line = im.linesize
    base = im.wptr()
    if px == 2 and kind > _BITS:  # Pillow blends 16-bit rows as if they held bytes
        px = 1
    keep, s, sline = _held(source, im, sx, sy, w, h, px)
    keep_mask, m, mline, msize = None, None, 0, 0
    if mask is not None:
        mpx = mask.pixelsize
        keep_mask, m, mline = _held(mask, im, sx, sy, w, h, mpx)
        msize = (h - 1) * mline + w * mpx
    check(lib.ti_paste(
        kind, px, s, (h - 1) * sline + w * px, sline, m, msize, mline,
        base + y * line + x * px, (h - 1) * line + w * px, line, w, h))


def _pixel_word(im, ink: int) -> int:
    """A colour's bytes repeated to fill four."""
    if im.pixelsize == 4:
        return ink
    return (ink & 255) * 0x01010101 if im.pixelsize == 1 else (ink & 0xFFFF) * 0x00010001


def _fill_box(im, ink, kind, mask, x, y, sx, sy, w, h, whole) -> None:
    if mask is im:
        if y == sy and x > sx and w > x - sx:
            for at, n in _strips(x - sx, w):
                _fill_box(im, ink, kind, mask, x + at, y, sx + at, sy, n, h, False)
            return
        if y > sy and h > y - sy:
            for at, n in _strips(y - sy, h):
                _fill_box(im, ink, kind, mask, x, y + at, sx, sy + at, w, n, False)
            return
    px, line = im.pixelsize, im.linesize
    base = im.overwrite() if whole else im.wptr()
    at, word = base + y * line + x * px, _pixel_word(im, ink)
    if px == 2:
        if kind == _COPY:
            word = (ink & 255) * 0x01010101  # Pillow fills 16-bit pixels with the low byte twice
        elif kind != _L:  # and treats masked rows as bytes
            px, at, word = 1, base + y * line + x, (ink & 255) * 0x01010101
    if kind == _L and im.mode in _HAS_ALPHA:
        kind = _L_OVER_ALPHA
    keep, m, mline, msize = None, None, 0, 0
    if mask is not None:
        mpx = mask.pixelsize
        keep, m, mline = _held(mask, im, sx, sy, w, h, mpx)
        msize = (h - 1) * mline + w * mpx
    check(lib.ti_fill(kind, px, word, m, msize, mline, at, (h - 1) * line + w * px, line, w, h))


def fill(mode: str, size=(256, 256), color=0) -> ImagingCore:
    size = index(size[0]), index(size[1])
    if mode in MODES and MODES[mode][2] != 2 and min(size) > 0 and planner.worth(size[0] * size[1] * MODES[mode][2]):
        im = ImagingCore(mode, size, plan=planner.solid(0))
        im.plan = planner.solid(_pixel_word(im, getink(im, color)))
        return im
    im = ImagingCore(mode, size, zero=False)
    ink = getink(im, color)
    if im.nbytes:
        if mode == "I;16B":
            ink = (ink & 255) << 8 | ink >> 8
        check(lib.ti_fill(
            _COPY, im.pixelsize, _pixel_word(im, ink), None, 0, 0, im.buf.ptr, im.nbytes, im.linesize, im.xsize, im.ysize))
    return im


def _with_palette(out, im):
    out.palette = None if im.palette is None else im.palette.copy()
    return out


def _blacken(im, x0: int, y0: int, x1: int, y1: int) -> None:
    w, h = (x1 - x0) * im.pixelsize, y1 - y0
    if w > 0 and h > 0:
        line = im.linesize
        check(lib.ti_fill(
            _COPY, 1, 0, None, 0, 0, im.buf.ptr + y0 * line + x0 * im.pixelsize, (h - 1) * line + w, line, w, h))


def crop(self, box) -> ImagingCore:
    x0, y0, x1, y1 = _box(box)
    w, h = max(0, x1 - x0), max(0, y1 - y0)
    if not (w and h and x0 >= 0 and y0 >= 0 and x1 <= self.xsize and y1 <= self.ysize):
        return _crop_over_edge(self, x0, y0, w, h)
    if w == self.xsize and self.plan is None and self.buf.stable:
        if h == self.ysize:
            return self.copy()
        if h * 4 >= self.ysize:
            # Whole rows: look at them in place. Small pieces are copied, so that they don't keep a
            # large image alive.
            part = self.buf.part(y0 * self.linesize, h * self.linesize)
            return _with_palette(ImagingCore(self.mode, (w, h), buf=part), self)
    out = view.crop(self, x0, y0, w, h)
    if out is None:
        out = _with_palette(ImagingCore(self.mode, (w, h), zero=False), self)
        _copy_box(self, x0, y0, out, 0, 0, w, h)
    return out


def _copy_box(source, x: int, y: int, out, at_x: int, at_y: int, w: int, h: int) -> None:
    px, line, oline = source.pixelsize, source.linesize, out.linesize
    row = w * px
    check(lib.ti_paste(
        _COPY, px, source.buf.ptr + y * line + x * px, (h - 1) * line + row, line, None, 0, 0,
        out.buf.ptr + at_y * oline + at_x * px, (h - 1) * oline + row, oline, w, h))


def _crop_over_edge(self, x0: int, y0: int, w: int, h: int) -> ImagingCore:
    """A crop that is empty or reaches past the image, where it is black."""
    out = _with_palette(ImagingCore(self.mode, (w, h), zero=False), self)
    sx, sy, dx, dy = max(0, x0), max(0, y0), max(0, -x0), max(0, -y0)
    w, h = min(w - dx, self.xsize - sx), min(h - dy, self.ysize - sy)
    if w <= 0 or h <= 0:
        _blacken(out, 0, 0, *out.size)
        return out
    _blacken(out, 0, 0, out.xsize, dy)
    _blacken(out, 0, dy + h, out.xsize, out.ysize)
    _blacken(out, 0, dy, dx, dy + h)
    _blacken(out, dx + w, dy, out.xsize, dy + h)
    _copy_box(self, sx, sy, out, dx, dy, w, h)
    return out


def expand(self, margin: int) -> ImagingCore:
    margin = index(margin)
    if margin > 2**31 - 1:
        raise OverflowError("signed integer is greater than maximum")
    if margin < -(2**31):
        raise OverflowError("signed integer is less than minimum")
    if margin == 0:
        return self.copy()
    if margin < 0:
        raise ValueError("bad kernel size")
    if margin > (2**31 - 1) // (margin * 4):
        raise ValueError("filter size too large")
    size = self.xsize + 2 * margin, self.ysize + 2 * margin
    if self.xsize == 0 or self.ysize == 0:
        return _with_palette(ImagingCore(self.mode, size), self)
    out = _with_palette(self.like(size=size), self)
    if self.pixelsize == 2:
        # Pillow walks 16-bit rows as bytes, so only the first half of each output row is written.
        out = _with_palette(ImagingCore(self.mode, size), self)
        half = Buffer((self.xsize + 2 * margin) * size[1])
        rows = Buffer(self.xsize * self.ysize)
        check(lib.ti_paste(_COPY, 1, self.buf.ptr, self.nbytes, self.linesize, None, 0, 0,
                           rows.ptr, rows.nbytes, self.xsize, self.xsize, self.ysize))
        check(lib.ti_expand(rows.ptr, rows.nbytes, 1, self.xsize, self.ysize, margin, half.ptr, half.nbytes))
        check(lib.ti_paste(_COPY, 1, half.ptr, half.nbytes, size[0], None, 0, 0,
                           out.buf.ptr, out.nbytes, out.linesize, size[0], size[1]))
        return out
    check(lib.ti_expand(
        self.buf.ptr, self.nbytes, self.pixelsize, self.xsize, self.ysize, margin, out.buf.ptr, out.nbytes))
    return out


def offset(self, xoffset: int, yoffset: int) -> ImagingCore:
    out = _with_palette(self.like(), self)
    w, h = self.size
    if w and h:
        dx, dy = -index(xoffset) % w, -index(yoffset) % h
        check(lib.ti_roll(self.buf.ptr, self.nbytes, self.linesize, h, dx * self.pixelsize, dy, out.buf.ptr, out.nbytes))
    return out


# -- bands -------------------------------------------------------------------


def _band_byte(im, band: int) -> int:
    """Which byte of a pixel holds `band`: two-band modes keep alpha last."""
    return 3 if im.bands == 2 and band == 1 else band


def _check_band(im, band: int) -> int:
    if im.type != UINT8:
        raise ValueError("image has wrong mode")
    band = index(band)
    if not 0 <= band < im.bands:
        raise ValueError("band index out of range")
    return band


def getband(self, band: int) -> ImagingCore:
    if self.type == UINT8 and self.bands == 1 and index(band) == 0:
        return self.copy()
    band = _check_band(self, band)
    later = plancolor.band(self, _band_byte(self, band))
    if later is not None:
        return later
    out = self.like("L")
    if out.nbytes:
        check(lib.ti_split(self.buf.ptr, self.nbytes, out.nbytes, 1, out.nbytes, _band_byte(self, band), out.buf.ptr, out.nbytes))
    return out


def split(self) -> tuple[ImagingCore, ...]:
    if self.type != UINT8:
        raise ValueError("image has wrong mode")
    if self.bands == 1:
        return (self.copy(),)
    later = plancolor.split(self)
    if later is not None:
        return later
    n = self.xsize * self.ysize
    if not n:
        return tuple(self.like("L") for _ in range(self.bands))
    # All bands go into one buffer in one call; each result is a window onto its part.
    gap = n + 63 & -64
    planes = Buffer(gap * self.bands)
    picks = sum(_band_byte(self, i) << 8 * i for i in range(self.bands))
    check(lib.ti_split(self.buf.ptr, self.nbytes, n, self.bands, gap, picks, planes.ptr, planes.nbytes))
    return tuple(ImagingCore("L", self.size, buf=planes.part(i * gap, n)) for i in range(self.bands))


def putband(self, image: ImagingCore, band: int) -> None:
    if not isinstance(image, ImagingCore):
        raise TypeError(f"argument 1 must be ImagingCore, not {type(image).__name__}")
    band = index(band)
    if image.bands != 1:
        raise ValueError("image has wrong mode")
    if not 0 <= band < self.bands:
        raise ValueError("band index out of range")
    if image.type != self.type or image.size != self.size:
        raise ValueError("images do not match")
    if self.bands == 1:
        if image.mode != self.mode:
            raise ValueError("images do not match")
        self.adopt(image.buf) if image.buf.stable else self.adopt(image.copy().buf)
        return
    n = self.xsize * self.ysize
    if n:
        check(lib.ti_put_band(image.buf.ptr, n, _band_byte(self, band), n, self.wptr(), self.nbytes))


def _constant_band(im, byte: int, value: int) -> None:
    """Sets one byte of every pixel. A shared buffer is copied and changed in the same pass."""
    if not im.nbytes:
        return
    keep, bits = 0xFFFFFFFF ^ 0xFF << byte * 8, value << byte * 8
    if im.buf.shares > 1:
        old, src = im.buf, im.buf.ptr
        dst = im.overwrite()
        check(lib.ti_set_bits(src, old.nbytes, dst, im.nbytes, keep, bits))
    else:
        check(lib.ti_set_bits(None, 0, im.buf.ptr, im.nbytes, keep, bits))


def fillband(self, band: int, color: int) -> None:
    band = _check_band(self, band)
    value = max(0, min(255, index(color)))
    if self.pixelsize == 1:
        paste(self, value, (0, 0, *self.size))
    else:
        _constant_band(self, _band_byte(self, band), value)


def setalpha(self) -> None:
    """RGB to RGBA in place, opaque."""
    if self.mode not in ("RGB", "RGBX"):
        raise ValueError("image has wrong mode")
    _constant_band(self, 3, 255)
    self.mode, self.bands = "RGBA", 4
    self._switch(self.buf)


def _first_bytes(band) -> Buffer:
    """A band's plane. Pillow reads 16-bit bands as if each row held bytes, so take that many."""
    if band.pixelsize == 1:
        return band.buf
    plane = Buffer(band.xsize * band.ysize)
    check(lib.ti_paste(_COPY, 1, band.buf.ptr, band.nbytes, band.linesize, None, 0, 0,
                       plane.ptr, plane.nbytes, band.xsize, band.xsize, band.ysize))
    return plane


def merge(mode: str, *bands) -> ImagingCore:
    if not 1 <= len(bands) <= 4:
        raise TypeError(f"function takes at {'least 2' if not bands else 'most 5'} arguments ({len(bands) + 1} given)")
    for i, band in enumerate(bands):
        if not isinstance(band, ImagingCore):
            raise TypeError(f"argument {i + 2} must be ImagingCore, not {type(band).__name__}")
    first = bands[0]
    for band in bands:
        if band.bands != 1 or (len(bands) > 1 and band.pixelsize == 4):
            raise ValueError("image has wrong mode")
        if band.size != first.size:
            raise ValueError("images do not match")
    if mode not in MODES:
        raise ValueError("unrecognized image mode")
    if MODES[mode][1] != len(bands):
        raise ValueError("wrong number of bands")
    if len(bands) == 1:
        if first.mode != mode:
            raise ValueError("images do not match")
        return first.copy()
    later = plancolor.merge(first, mode, bands)
    out = first.like(mode) if later is None else later
    if first.palette is not None:  # without one, "PA" keeps the empty palette it starts with
        _with_palette(out, first)
    n = first.xsize * first.ysize
    if n and later is None:
        planes = [_first_bytes(band) for band in bands]
        args = [v for plane in planes for v in (plane.ptr, n)] + [None, 0] * (4 - len(bands))
        check(lib.ti_merge(*args, len(bands), n, out.buf.ptr, out.nbytes))
    return out


def install(cls, module) -> None:
    for f in (paste, crop, expand, offset, getband, split, putband, fillband, setalpha):
        setattr(cls, f.__name__, f)
    by_connector("crop", "paste", "split")
    module.fill, module.merge = fill, merge
    if connector is not None:
        connector.small(cls, fill, merge, *map(address, ("ti_bbox", "ti_getcolors", "ti_split", "ti_nearest", "ti_merge", "ti_paste")))
        module.fill, module.merge = connector.fill, connector.merge
