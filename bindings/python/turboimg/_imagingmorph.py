"""Replaces Pillow's `_imagingmorph` C module: 3x3 binary morphology for ImageMorph.

Images are `ImagingCore` objects, or the capsules `Image.getim()` returns.
"""
from __future__ import annotations

import ctypes
from ctypes import c_uint32, c_uint64
from itertools import chain, repeat

from ._core.buffers import Buffer
from ._core.cstruct import ImageStruct
from ._core.image import UINT8, ImagingCore
from ._core.native import check, connector, lib
from ._core.stats import long_list, quietly

_LUT_SIZE = 512
_is_capsule = ctypes.pythonapi.PyCapsule_IsValid
_is_capsule.restype, _is_capsule.argtypes = ctypes.c_int, (ctypes.py_object, ctypes.c_char_p)
_pointer = ctypes.pythonapi.PyCapsule_GetPointer
_pointer.restype, _pointer.argtypes = ctypes.c_void_p, (ctypes.py_object, ctypes.c_char_p)


class _Rows:
    """An image behind a capsule. Its rows can be anywhere, so they are copied in and out."""

    def __init__(self, capsule):
        self.capsule = capsule  # owns the rows
        s = ImageStruct.from_address(_pointer(capsule, b"Pillow Imaging"))
        self.type, self.bands, self.xsize, self.ysize = s.type, s.bands, s.xsize, s.ysize
        self.size = self.xsize, self.ysize
        self.rows = (ctypes.c_void_p * self.ysize).from_address(s.image) if self.ysize else ()

    def read(self) -> Buffer:
        w, buf = self.xsize, Buffer(self.xsize * self.ysize)
        for y, row in enumerate(self.rows):
            ctypes.memmove(buf.ptr + y * w, row, w)
        return buf

    def write(self, buf: Buffer) -> None:
        w = self.xsize
        for y, row in enumerate(self.rows):
            ctypes.memmove(row, buf.ptr + y * w, w)


def _image(x):
    if isinstance(x, ImagingCore):
        return x
    if _is_capsule(x, b"Pillow Imaging"):
        return _Rows(x)
    raise TypeError("Expected 'Pillow Imaging' Capsule")


def _pixels(im) -> Buffer:
    return im.buf if isinstance(im, ImagingCore) else im.read()


def _check_lut(lut) -> bytes:
    if isinstance(lut, str):
        lut = lut.encode()
    elif not isinstance(lut, bytes):
        raise TypeError(f"argument 1 must be read-only bytes-like object, not {type(lut).__name__}")
    if len(lut) < _LUT_SIZE:
        raise RuntimeError("The morphology LUT has the wrong size")
    return lut


def _check_type(*ims) -> None:
    if any(im.type != UINT8 or im.bands != 1 for im in ims):
        raise RuntimeError("Unsupported image type")


def _run(lut: bytes, care: int, src: Buffer, w: int, h: int, dst: Buffer | int) -> int:
    changed = c_uint64()
    ptr = dst if isinstance(dst, int) else dst.ptr
    check(lib.ti_morph(lut, len(lut), care, src.ptr, w * h, w, h, ptr, w * h, ctypes.byref(changed), 1))
    return changed.value


def _positions(src: Buffer, w: int, h: int) -> list[tuple[int, int]]:
    counts, total = (c_uint32 * h)(), c_uint64()
    check(lib.ti_positions(src.ptr, w * h, w, None, 0, counts, h, ctypes.byref(total), 1))
    n = total.value
    if not n:
        return []
    xs = Buffer(n * 4)
    check(lib.ti_positions(src.ptr, w * h, w, xs.ptr, n, counts, h, ctypes.byref(total), 1))
    if connector is not None:
        return quietly(lambda: connector.positions(xs.ptr, ctypes.addressof(counts), w, h, n), n)
    columns = memoryview((c_uint32 * n).from_address(xs.ptr)).cast("B").cast("I").tolist()
    return long_list(zip(columns, chain.from_iterable(map(repeat, range(h), counts))), n)


def apply(lut, imgin, imgout) -> int:
    lut = _check_lut(lut)
    imgin, imgout = _image(imgin), _image(imgout)
    w, h = imgin.size
    if not w or not h:
        return 0
    _check_type(imgin, imgout)
    if imgout.size != imgin.size:
        raise ValueError("images do not match")
    src = _pixels(imgin)
    if isinstance(imgout, ImagingCore):
        ptr = imgout.wptr()
        if imgout.buf is not src:
            return _run(lut, 1, src, w, h, ptr)
    dst = Buffer(w * h)
    changed = _run(lut, 1, src, w, h, dst)
    if isinstance(imgout, ImagingCore):
        ctypes.memmove(imgout.wptr(), dst.ptr, w * h)
    else:
        imgout.write(dst)
    return changed


def match(lut, imgin) -> list[tuple[int, int]]:
    lut = _check_lut(lut)
    imgin = _image(imgin)
    _check_type(imgin)
    w, h = imgin.size
    if w < 3 or h < 3:
        return []
    hits = Buffer(w * h)
    _run(lut, 0xFF, _pixels(imgin), w, h, hits)
    return _positions(hits, w, h)


def get_on_pixels(img) -> list[tuple[int, int]]:
    img = _image(img)
    w, h = img.size
    if not w or not h:
        return []
    _check_type(img)
    return _positions(_pixels(img), w, h)
