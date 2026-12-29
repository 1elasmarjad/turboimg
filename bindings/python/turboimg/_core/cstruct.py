"""Pillow's C view of an image: a "Pillow Imaging" capsule over our own memory.

C extensions built for Pillow 13 (FreeType text, LittleCMS, third-party ones) read and write
through this struct, so they work on turboimg images without a copy.
"""
from __future__ import annotations

import collections
import ctypes
from ctypes import c_char, c_char_p, c_int, c_uint8, c_void_p

from .native import connector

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
_NAME = b"Pillow Imaging"
_recent: collections.deque = collections.deque(maxlen=8)


def capsule(im) -> object:
    """A capsule C code can read and write `im` through.

    The struct lives as long as `im`, because FreeType text drops the capsule first and draws
    afterwards. An image keeps one struct for life, so an older capsule sees new memory too.
    Like Pillow's, the capsule keeps `im` alive, but only the C connector can do that: a destructor
    written in Python fails when C drops a capsule with an exception pending. Without it, the last few
    images are kept, which covers `Image.new(...).getim()` handed straight to a C function.
    """
    base, n, h = im.wptr(), im.linesize, im.ysize
    view = getattr(im, "cview", None)
    if view is None or view[0].block != base:
        rows = (c_void_p * max(h, 1))(*range(base, base + n * h, n)) if n else (c_void_p * max(h, 1))()
        s = ImageStruct() if view is None else view[0]
        s.mode, s.type, s.bands, s.xsize, s.ysize = MODE_IDS[im.mode], im.type, im.bands, im.xsize, h
        s.depth = {1: 8, 2: 16, 4: 32}[im.pixelsize]
        s.pixelsize, s.linesize, s.block = im.pixelsize, n, base
        s.image = ctypes.addressof(rows)
        if im.pixelsize == 4:
            s.image32 = s.image
        else:
            s.image8 = s.image  # Pillow sets it for two byte pixels too.
        im.cview = view = (s, rows, PaletteStruct())
    s, _, pal = view
    s.mode, s.read_only = MODE_IDS[im.mode], im.readonly
    if im.palette is None:
        s.palette = None
    else:
        pal.mode, pal.size = MODE_IDS[im.palette.mode], im.palette.size
        ctypes.memmove(pal.palette, bytes(im.palette.data), 1024)
        s.palette = ctypes.addressof(pal)
    if connector is not None:
        return connector.capsule(ctypes.addressof(s), im)
    _recent.append(im)
    return _new(ctypes.addressof(s), _NAME, None)
