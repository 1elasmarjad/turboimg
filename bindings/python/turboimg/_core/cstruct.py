"""Pillow's C view of an image: a "Pillow Imaging" capsule over our own memory.

C extensions built for Pillow 13 (FreeType text, LittleCMS, third-party ones) read and write
through this struct, so they work on turboimg images without a copy.
"""
from __future__ import annotations

import ctypes
import itertools
from ctypes import c_char, c_char_p, c_int, c_uint8, c_void_p

MODE_IDS = {m: i for i, m in enumerate((
    "", "1", "CMYK", "F", "HSV", "I", "L", "LA", "LAB", "La", "P", "PA", "RGB", "RGBA", "RGBX", "RGBa", "YCbCr",
    "I;16", "I;16L", "I;16B", "I;16N",
))}


class PaletteStruct(ctypes.Structure):
    _fields_ = [("mode", c_int), ("size", c_int), ("palette", c_uint8 * 1024), ("cache", c_void_p), ("keep", c_int)]


class ImageStruct(ctypes.Structure):
    _fields_ = [
        ("mode", c_int), ("type", c_int), ("depth", c_int), ("bands", c_int), ("xsize", c_int), ("ysize", c_int),
        ("palette", c_void_p), ("image8", c_void_p), ("image32", c_void_p), ("image", c_void_p), ("block", c_void_p),
        ("blocks", c_void_p), ("pixelsize", c_int), ("linesize", c_int), ("destroy", c_void_p), ("refcount", c_int),
        ("band_names", c_char * 12), ("arrow_band_format", c_char * 2), ("read_only", c_int),
        ("arrow_array_capsule", c_void_p), ("blocks_count", c_int), ("lines_per_block", c_int),
        ("mutex", c_uint8 * 8),
    ]


_new = ctypes.pythonapi.PyCapsule_New
_new.restype, _new.argtypes = ctypes.py_object, (c_void_p, c_char_p, c_void_p)
_set_context = ctypes.pythonapi.PyCapsule_SetContext
_set_context.restype, _set_context.argtypes = c_int, (ctypes.py_object, c_void_p)
_get_context = ctypes.pythonapi.PyCapsule_GetContext
_get_context.restype, _get_context.argtypes = c_void_p, (c_void_p,)
_NAME = b"Pillow Imaging"
_ids = itertools.count(1)
_alive: dict[int, tuple] = {}


@ctypes.PYFUNCTYPE(None, c_void_p)
def _release(capsule):
    _alive.pop(_get_context(capsule), None)


_release_ptr = ctypes.cast(_release, c_void_p)


def capsule(im) -> object:
    """A capsule C code can read and write `im` through. It keeps the pixels alive.

    The struct lives as long as the image as well as the capsule: FreeType text drops the capsule
    first and draws afterwards, which is fine in Pillow, where the struct is the image.
    """
    base, n, h = im.wptr(), im.linesize, im.ysize
    rows = (c_void_p * max(h, 1))(*range(base, base + n * h, n)) if n else (c_void_p * max(h, 1))()
    s = ImageStruct()
    s.mode, s.type, s.bands, s.xsize, s.ysize = MODE_IDS[im.mode], im.type, im.bands, im.xsize, im.ysize
    s.depth = {1: 8, 2: 16, 4: 32}[im.pixelsize]
    s.pixelsize, s.linesize, s.read_only, s.block = im.pixelsize, n, im.readonly, base
    s.image = ctypes.addressof(rows)
    if im.pixelsize == 4:
        s.image32 = s.image
    else:
        s.image8 = s.image  # Pillow sets it for two byte pixels too.
    pal = None
    if im.palette is not None:
        pal = PaletteStruct(MODE_IDS[im.palette.mode], im.palette.size)
        ctypes.memmove(pal.palette, bytes(im.palette.data), 1024)
        s.palette = ctypes.addressof(pal)
    cap = _new(ctypes.addressof(s), _NAME, _release_ptr)
    key = next(_ids)
    im.cview = _alive[key] = (s, rows, pal, im.buf)
    _set_context(cap, key)
    return cap
