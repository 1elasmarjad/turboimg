"""quantize, and conversions to a palette or to dithered black and white."""
from __future__ import annotations

import ctypes

from .image import ImagingCore, Palette
from .native import check, lib


def to_bilevel(im: ImagingCore, out: ImagingCore | None) -> ImagingCore:
    if im.mode not in ("L", "RGB"):
        raise ValueError("conversion not supported")
    out = target_image(im, "1", out)
    check(lib.ti_dither_bilevel(im.rptr, im.nbytes, im.pixelsize, out.wptr(), out.nbytes, im.xsize, im.ysize))
    return out


def target_image(im: ImagingCore, mode: str, out: ImagingCore | None) -> ImagingCore:
    if out is None:
        return im.like(mode)
    if out.mode != mode or out.size != im.size:
        raise ValueError("images do not match")
    return out



def _web_palette() -> Palette:
    """`ImagingPaletteNewBrowser`: a 6x6x6 cube after ten black entries."""
    pal = Palette("RGB")
    pal.data[40:904] = b"".join(bytes((r, g, b, 255)) for b in range(0, 256, 51) for g in range(0, 256, 51) for r in range(0, 256, 51))
    pal.size = 226
    return pal


def _gray_palette() -> Palette:
    pal = Palette("RGB")
    pal.data[:] = b"".join(bytes((i, i, i, 255)) for i in range(256))
    pal.size = 256
    return pal


_WEB = _GRAY = None
# Nearest-entry tables of the last few palettes. Pillow keeps the same table on the palette object.
_cells: dict[bytes, ctypes.Array] = {}


def _cells_of(pal: Palette):
    key = bytes(pal.data[:pal.size * 4])
    table = _cells.pop(key, None)
    if table is None:
        table = (ctypes.c_uint8 * 262144)()
        check(lib.ti_palette_cells(key, len(key), pal.size, table, 262144))
        while len(_cells) >= 4:
            _cells.pop(next(iter(_cells)), None)
    _cells[key] = table
    return table


def to_palette(im: ImagingCore, mode: str, palette: Palette | None, dither: int, out: ImagingCore | None) -> ImagingCore:
    global _WEB, _GRAY
    if im.mode not in ("L", "RGB", "RGBX", "RGBA", "RGBa"):
        raise ValueError("conversion not supported")
    if palette is not None and palette.size == 0:
        raise ValueError("empty palette")
    out = target_image(im, mode, out)
    n = im.xsize * im.ysize
    if im.mode == "L":
        if palette is None:
            palette = _GRAY = _GRAY or _gray_palette()
        if mode == "PA":
            check(lib.ti_convert(60, im.rptr, im.nbytes, n, out.wptr(), out.nbytes))
        else:
            ctypes.memmove(out.wptr(), im.rptr, im.nbytes)
    else:
        web = palette is None
        if web:
            palette = _WEB = _WEB or _web_palette()
        index = im.like("P") if mode == "PA" else out
        check(lib.ti_to_palette(im.rptr, im.nbytes, im.xsize, im.ysize, index.wptr(), index.nbytes,
                                None if web else _cells_of(palette), 0 if web else 262144, palette.ptr, 1024, bool(dither)))
        if index is not out:
            check(lib.ti_convert(60, index.rptr, n, n, out.wptr(), out.nbytes))
    out.palette = palette.copy()
    return out


def install(cls) -> None:
    pass
