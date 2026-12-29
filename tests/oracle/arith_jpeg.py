"""Writes arithmetic-coded JPEG files, which Pillow reads but has no option to write.

This calls the libjpeg inside the installed Pillow. The offsets are those of `jpeg_compress_struct` in
jpeglib.h on 64-bit Linux with ABI version 62, the one Pillow's wheels use.
"""
from __future__ import annotations

import ctypes
import glob
import os

import PIL

SIZE = 520
GREY, RGB, YCC, CMYK = 1, 2, 3, 4


def library():
    """The libjpeg of the installed Pillow, or None where it isn't a file of its own."""
    found = glob.glob(os.path.join(os.path.dirname(PIL.__path__[0]), "pillow.libs", "libjpeg*"))
    if not found or ctypes.sizeof(ctypes.c_long) != 8:
        return None
    lib = ctypes.CDLL(found[0])
    return lib if hasattr(lib, "jpeg_mem_dest") else None


def encode(im, *, quality=75, sampling=((2, 2),), progressive=False, restart=0, dc=(0, 1), ac=5, single=False, arith=True):
    """`im` ('L', 'RGB' or 'CMYK') as a file. `dc` and `ac` are the conditioning values, `single` gives each
    component a scan of its own."""
    lib = library()
    w, h = im.size
    bands = len(im.getbands())
    pixels = im.tobytes()
    info = ctypes.create_string_buffer(SIZE + 64)
    err = ctypes.create_string_buffer(256)
    at = ctypes.addressof(info)

    def put(offset, value, kind=ctypes.c_int):
        kind.from_address(at + offset).value = value

    lib.jpeg_std_error.restype = ctypes.c_void_p
    put(0, lib.jpeg_std_error(err), ctypes.c_void_p)
    lib.jpeg_CreateCompress(info, 62, ctypes.c_size_t(SIZE))
    out, size = ctypes.c_void_p(), ctypes.c_ulong()
    lib.jpeg_mem_dest(info, ctypes.byref(out), ctypes.byref(size))
    put(48, w)
    put(52, h)
    put(56, bands)
    put(60, {1: GREY, 3: RGB, 4: CMYK}[bands])
    lib.jpeg_set_defaults(info)
    lib.jpeg_set_quality(info, quality, 1)
    comps = ctypes.c_void_p.from_address(at + 88).value
    for i, (across, down) in enumerate(sampling[:bands]):
        ctypes.c_int.from_address(comps + 96 * i + 8).value = across
        ctypes.c_int.from_address(comps + 96 * i + 12).value = down
    for t in range(16):
        ctypes.c_uint8.from_address(at + 192 + t).value = dc[0]
        ctypes.c_uint8.from_address(at + 208 + t).value = dc[1]
        ctypes.c_uint8.from_address(at + 224 + t).value = ac
    put(260, int(arith))
    put(280, restart)
    if progressive:
        lib.jpeg_simple_progression(info)
    elif single:
        # Nine ints a scan: how many components, which, and the four numbers of a scan header.
        scans = (ctypes.c_int * (9 * bands))()
        for i in range(bands):
            scans[9 * i], scans[9 * i + 1], scans[9 * i + 6] = 1, i, 63
        put(240, bands)
        put(248, ctypes.addressof(scans), ctypes.c_void_p)
    lib.jpeg_start_compress(info, 1)
    row = ctypes.c_char_p()
    for y in range(h):
        row.value = pixels[y * w * bands:(y + 1) * w * bands]
        lib.jpeg_write_scanlines(info, ctypes.byref(row), 1)
    lib.jpeg_finish_compress(info)
    data = ctypes.string_at(out, size.value)
    lib.jpeg_destroy_compress(info)
    ctypes.CDLL(None).free(out)
    return data
