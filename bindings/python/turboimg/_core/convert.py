"""convert, convert_into, convert_matrix and convert_transparent. Lookup tables live in `lut`, quantisation in `quantize`."""
from __future__ import annotations

import ctypes

from . import lut, plancolor, quantize
from . import plan as planner
from .image import ImagingCore, Palette
from .native import check, lib
from .quantize import target_image

# Conversion numbers of `core/ops/convert_run.blood`.
_COLOUR = {
    "L": 40, "1": 41, "LA": 1, "I": 27, "F": 28, "I;16": 101, "I;16L": 101, "I;16N": 101, "I;16B": 106,
    "RGB": 0, "RGBA": 0, "RGBX": 0, "CMYK": 6, "YCbCr": 8, "HSV": 10,
}
_BYTE = {"LA": 60, "RGB": 60, "RGBA": 60, "RGBX": 60, "I": 61, "F": 62, "CMYK": 63, "YCbCr": 64, "HSV": 65}


def _but(table: dict, drop: str = "", **more) -> dict:
    return {k: v for k, v in table.items() if k not in drop.split()} | more


_SHORT = "I;16 I;16L I;16N I;16B"
OPS = {
    "1": {m: op + 10 for m, op in _BYTE.items()} | {"L": 130},
    "L": _BYTE | {"1": 131, "I;16": 120, "I;16L": 120, "I;16N": 120, "I;16B": 125},
    "LA": {"L": 42, "La": 21, "RGB": 26, "RGBA": 20, "RGBX": 20, "CMYK": 23, "YCbCr": 24, "HSV": 25},
    "La": {"LA": 22},
    "I": {"L": 43, "F": 29, "RGB": 31, "RGBA": 31, "RGBX": 31, "HSV": 32,
          "I;16": 100, "I;16L": 100, "I;16N": 100, "I;16B": 105},
    "F": {"L": 44, "I": 30},
    "RGB": _but(_COLOUR, "RGB", La=1, RGBa=0),
    "RGBA": _but(_COLOUR, "RGBA " + _SHORT, LA=2, RGBa=3),
    "RGBa": {"RGBA": 4, "RGB": 5},
    "RGBX": _but(_COLOUR, "RGBA RGBX " + _SHORT),
    "CMYK": {"RGB": 7, "RGBA": 7, "RGBX": 7, "HSV": 12},
    "YCbCr": {"L": 42, "LA": 26, "RGB": 9},
    "HSV": {"RGB": 11},
    "I;16": {"I": 80, "F": 81, "RGB": 82, "L": 110},
    "I;16L": {"I": 80, "F": 81, "L": 110},
    "I;16N": {"I": 80, "F": 81, "L": 110},
    "I;16B": {"I": 85, "F": 86, "L": 115},
}
_FROM_PALETTE = ("1", "L", "LA", "P", "PA", "I", "F", "RGB", "RGBA", "RGBX", "CMYK", "YCbCr", "HSV")
_convert = lib.ti_convert


def _run(op: int, im: ImagingCore, out: ImagingCore) -> ImagingCore:
    n = im.xsize * im.ysize
    check(_convert(op, im.rptr, im.nbytes, n, out.wptr(), out.nbytes))
    return out


def _palette_table(pal: Palette, mode: str, has_alpha: bool):
    """What each of the 256 indices becomes in `mode`: four bytes an entry, or one for `1` and `L`."""
    if mode in ("RGBA", "RGBX"):
        return pal.ptr
    op = _COLOUR[mode]
    if mode == "LA" and not has_alpha:
        op = 2
    wide = mode not in ("1", "L")
    table = (ctypes.c_uint8 * (1024 if wide else 256))()
    source = pal.data
    if mode in ("YCbCr", "HSV"):  # these copy alpha through, and Pillow goes by way of opaque RGB
        source = bytearray(1024)
        check(_convert(0, pal.ptr, 1024, 256, (ctypes.c_char * 1024).from_buffer(source), 1024))
    check(_convert(op, (ctypes.c_char * 1024).from_buffer(source), 1024, 256, table, len(table)))
    return table


def _from_palette(im: ImagingCore, mode: str, out: ImagingCore | None) -> ImagingCore:
    if im.palette is None:
        raise ValueError("no palette")
    if mode not in _FROM_PALETTE:
        raise ValueError("conversion not supported")
    out = target_image(im, mode, out)
    has_alpha = im.mode == "PA"
    if mode in ("P", "PA"):
        out.palette = im.palette.copy()
        if has_alpha:
            return _run(42, im, out)
        table = (ctypes.c_uint32 * 256)(*[i * 0x010101 | pal_a << 24 for i, pal_a in enumerate(
            b"\xff" * 256 if im.palette.mode == "RGB" else im.palette.data[3::4])])
        return lut.wide(im, out, table)
    table = _palette_table(im.palette, mode, has_alpha)
    if mode in ("1", "L"):
        return lut.narrow(im, out, table)
    return lut.wide(im, out, table, keep_alpha=has_alpha and mode in ("RGBA", "RGBX", "LA"))


def _convert_core(im: ImagingCore, mode: str, palette: Palette | None, dither: int, out: ImagingCore | None = None) -> ImagingCore:
    if mode not in OPS and mode not in ("P", "PA", "LAB"):
        if im.palette is None:
            raise ValueError("image has wrong mode")
        mode = im.palette.mode
    if im.mode == mode:
        if out is None:
            return im.copy()
        target_image(im, mode, out)
        ctypes.memmove(out.wptr(), im.rptr, im.nbytes)
        if im.palette is not None:
            out.palette = im.palette.copy()
        return out
    if im.mode in ("P", "PA"):
        return _from_palette(im, mode, out)
    if mode in ("P", "PA"):
        return quantize.to_palette(im, mode, palette, dither, out)
    if dither and mode == "1":
        return quantize.to_bilevel(im, out)
    op = OPS.get(im.mode, {}).get(mode)
    if op is None:
        raise ValueError(f"conversion from {im.mode} to {mode} not supported")
    if out is None and im.plan is not None:
        plain = planner.recolour(im, lambda one: _run(op, one, target_image(one, mode, None)))
        if plain is not None:
            return plain
    if out is None:
        later = plancolor.convert(im, op, mode)
        if later is not None:
            return later
    return _run(op, im, target_image(im, mode, out))


def _mode_name(mode) -> str:
    if not isinstance(mode, str):
        raise TypeError(f"argument 1 must be str, not {type(mode).__name__}")
    return mode


_NO_PALETTE = object()


def convert(self, mode, dither=0, paletteimage=_NO_PALETTE, /):
    _mode_name(mode)
    palette = None
    if paletteimage is not _NO_PALETTE:
        if not isinstance(paletteimage, ImagingCore):
            raise ValueError("palette argument must be image with mode 'P'")
        palette = paletteimage.palette
        if palette is None:
            raise ValueError("null palette")
    return _convert_core(self, mode, palette, dither)


def convert_into(self, out, /):
    if not isinstance(out, ImagingCore):
        raise TypeError(f"argument 1 must be ImagingCore, not {type(out).__name__}")
    _convert_core(self, out.mode, None, 0, out)


def convert_matrix(self, mode, matrix, /):
    _mode_name(mode)
    if len(matrix) not in (4, 12):
        raise TypeError("matrix must be tuple of length 4 or 12")
    m = (ctypes.c_float * 12)(*matrix)
    if self.bands != 3 or mode != "L" and (mode != "RGB" or len(matrix) == 4):
        raise ValueError("image has wrong mode")
    later = plancolor.matrix(self, mode, bytes(m))
    if later is not None:
        return later
    out = self.like(mode)
    check(lib.ti_convert_matrix(self.rptr, self.nbytes, self.xsize * self.ysize, out.wptr(), out.nbytes, m, 12, mode == "L"))
    return out


def convert_transparent(self, mode, transparency, /):
    _mode_name(mode)
    if hasattr(type(transparency), "__getitem__") and not isinstance(transparency, dict):
        r, g, b = _three(transparency)
    else:
        r, g, b = _int(transparency), 0, 0
    source = self.mode
    if source == "RGB" and mode in ("RGBA", "RGBa", "LA", "La"):
        op = 1 if mode in ("LA", "La") else 0
    elif source in ("1", "I", "I;16", "L") and mode in ("RGBA", "LA"):
        op, g, b = OPS[source]["RGB"], r, r
    else:
        name = mode if mode in OPS or mode in ("P", "PA", "LAB") else ""
        raise ValueError(f"conversion from {source} to {name} not supported in convert_transparent")
    colour = (r & 255) | (g & 255) << 8 | (b & 255) << 16
    cleared = 0 if mode in ("RGBa", "La") else (r & 255) * 0x010101 if mode == "LA" else colour
    out = self.like(mode)
    check(lib.ti_convert_keyed(op, self.rptr, self.nbytes, self.xsize * self.ysize, out.wptr(), out.nbytes,
                               colour | 0xFF000000, cleared, op == 1))
    return out


def _int(v) -> int:
    if not hasattr(type(v), "__index__"):
        raise TypeError(f"'{type(v).__name__}' object cannot be interpreted as an integer")
    return v.__index__()


def _three(seq) -> tuple[int, int, int]:
    if isinstance(seq, (str, bytes, bytearray)):
        raise TypeError(f"argument 2 must be 3-item tuple, not {type(seq).__name__}")
    if len(seq) != 3:
        raise TypeError(f"argument 2 must be tuple of length 3, not {len(seq)}")
    return _int(seq[0]), _int(seq[1]), _int(seq[2])


def install(cls, module) -> None:
    for f in (convert, convert_into, convert_matrix, convert_transparent):
        setattr(cls, f.__name__, f)
    lut.install(cls)
    quantize.install(cls)
