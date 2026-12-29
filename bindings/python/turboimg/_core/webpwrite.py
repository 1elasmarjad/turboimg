"""Encoding WebP pictures and wrapping them in a file: `WebPEncode` and what libwebp's muxer does."""
from __future__ import annotations

import ctypes
from ctypes import c_uint64, c_void_p
from struct import pack

from .buffers import Buffer
from .cstruct import MODE_IDS, ImageStruct
from .native import TOO_SMALL, UNSUPPORTED, check, lib
from .webpfile import ALPHA, ANIMATION, EXIF, ICCP, XMP

WIDEST = 16383
OUT_OF_MEMORY, BAD_DIMENSION, PARTITION0_OVERFLOW = 1, 5, 6
_MOST_CANVAS = 1 << 24
_valid = ctypes.pythonapi.PyCapsule_IsValid
_valid.restype, _valid.argtypes = ctypes.c_int, (ctypes.py_object, ctypes.c_char_p)
_pointer = ctypes.pythonapi.PyCapsule_GetPointer
_pointer.restype, _pointer.argtypes = c_void_p, (ctypes.py_object, ctypes.c_char_p)
_MODES = {MODE_IDS["RGB"]: 0, MODE_IDS["RGBX"]: 0, MODE_IDS["RGBA"]: 1}


class Failure(Exception):
    """`args[0]` is a WebPEncodingError."""


def config(lossless: int, quality: float, alpha_quality: float, method: int, exact: int = 0) -> tuple:
    alpha_quality = int(alpha_quality) if abs(alpha_quality) < 2**31 else -1
    if lossless not in (0, 1) or not 0 <= quality <= 100 or not 0 <= alpha_quality <= 100 or not 0 <= method <= 6 or exact not in (0, 1):
        raise ValueError("invalid configuration")
    return lossless, quality, alpha_quality, method, exact


def image_of(capsule) -> ImageStruct:
    if not _valid(capsule, b"Pillow Imaging"):
        raise TypeError("Expected 'Pillow Imaging' Capsule")
    return ImageStruct.from_address(_pointer(capsule, b"Pillow Imaging"))


def pixels(s: ImageStruct) -> tuple[int, int]:
    """Address of the RGBA rows, and whether the fourth byte is alpha."""
    if s.mode not in _MODES:
        raise ValueError("unsupported image mode")
    return s.block or 0, _MODES[s.mode]


def encode(ptr: int, w: int, h: int, alpha: int, how: tuple, smooth: int = 60) -> list[tuple[bytes, bytes]]:
    """The chunks for one picture: `ALPH` if it is lossy with alpha, then the picture."""
    lossless, quality, alpha_quality, method, exact = how
    if w > WIDEST or h > WIDEST:
        raise Failure(BAD_DIMENSION)
    n, room, sizes = w * h * 4, w * h * 5 + 8192, (c_uint64 * 2)()
    while True:
        out = Buffer(room)
        if lossless:
            r = lib.ti_webp_lossless_encode(ptr, n, w, h, alpha, exact, quality, method, out.unread(), room, sizes, 1)
        else:
            r = lib.ti_webp_lossy_encode(
                ptr, n, w, h, alpha, exact, quality, alpha_quality, method, smooth, out.unread(), room, sizes, 2)
        if r != TOO_SMALL:
            break
        room = sizes[0] + sizes[1]
    if r == UNSUPPORTED:
        raise Failure(OUT_OF_MEMORY if lossless else PARTITION0_OVERFLOW)
    check(r)
    a, b = sizes[0], sizes[1]
    if lossless:
        return [(b"VP8L", ctypes.string_at(out.ptr, a))]
    body = [(b"VP8 ", ctypes.string_at(out.ptr + a, b))]
    return [(b"ALPH", ctypes.string_at(out.ptr, a)), *body] if a else body


def chunk(tag: bytes, body: bytes) -> list[bytes]:
    return [tag, pack("<I", len(body)), body, b"\0"[: len(body) & 1]]


def disk_size(chunks) -> int:
    """Bytes `WebPEncode` would have written for these."""
    body = 12 + sum(8 + len(b) + (len(b) & 1) for _, b in chunks)
    return body + 18 if len(chunks) > 1 else body


def _u24(v: int) -> bytes:
    return pack("<I", v)[:3]


def has_alpha(chunks) -> bool:
    tag, body = chunks[-1]
    return len(chunks) > 1 or (tag == b"VP8L" and bool(body[4] & 0x10))


class Frame:
    """A picture's chunks and how to show it. The chunks may still be on their way, as a future."""

    __slots__ = ("x", "y", "width", "height", "_chunks", "blend", "clear", "duration")

    def __init__(self, x, y, width, height, chunks, blend=False):
        self.x, self.y, self.width, self.height, self._chunks = x, y, width, height, chunks
        self.blend, self.clear, self.duration = blend, False, 0

    @property
    def chunks(self) -> list:
        if not isinstance(self._chunks, list):
            self._chunks = self._chunks.result()
        return self._chunks

    @property
    def size(self) -> int:
        return disk_size(self.chunks)


def assemble(size, chunks=None, frames=None, params=None, icc=b"", exif=b"", xmp=b"") -> bytes:
    """`WebPMuxAssemble`: a still picture's `chunks`, or an animation's `frames`."""
    pictures = [chunks] if frames is None else [f.chunks for f in frames]
    flags = (ICCP if icc else 0) | (EXIF if exif else 0) | (XMP if xmp else 0) | (ANIMATION if frames else 0)
    if any(len(c) > 1 for c in pictures):
        flags |= ALPHA
    out: list[bytes] = []
    if flags:
        if any(has_alpha(c) for c in pictures):
            flags |= ALPHA
        w, h = size
        out += chunk(b"VP8X", pack("<I", flags) + _u24(w - 1) + _u24(h - 1))
    if icc:
        out += chunk(b"ICCP", icc)
    if frames:
        out += chunk(b"ANIM", params)
        for f in frames:
            head = (f.x // 2, f.y // 2, f.width - 1, f.height - 1, f.duration)
            body = [*map(_u24, head), bytes([(not f.blend) * 2 + f.clear])]
            for tag, data in f.chunks:
                body += chunk(tag, data)
            out += chunk(b"ANMF", b"".join(body))
    else:
        for tag, data in chunks:
            out += chunk(tag, data)
    if exif:
        out += chunk(b"EXIF", exif)
    if xmp:
        out += chunk(b"XMP ", xmp)
    n = sum(map(len, out)) + 4
    return b"".join([b"RIFF", pack("<I", n), b"WEBP", *out])


def text(value, position: int) -> bytes:
    """What `PyArg_ParseTuple` accepts for `s#`."""
    if isinstance(value, bytes):
        return value
    if isinstance(value, str):
        return value.encode()
    try:
        view = memoryview(value)
    except TypeError:
        view = None
    if view is None or not view.readonly:
        raise TypeError(f"argument {position} must be read-only bytes-like object, not {type(value).__name__}")
    return view.tobytes()


def webp_encode(capsule, lossless, quality, alpha_quality, icc, method, exact, exif, xmp) -> bytes:
    icc, exif, xmp = text(icc, 5), text(exif, 8), text(xmp, 9)
    s = image_of(capsule)
    how = config(lossless, quality, alpha_quality, method, exact)
    ptr, alpha = pixels(s)
    w, h = s.xsize, s.ysize
    try:
        if w <= 0 or h <= 0:
            raise Failure(BAD_DIMENSION)
        chunks = encode(ptr, w, h, alpha, how)
    except Failure as e:
        code = e.args[0]
        more = f": Image size exceeds WebP limit of {WIDEST} pixels" if code == BAD_DIMENSION else ""
        raise ValueError(f"encoding error {code}{more}") from None
    return assemble((w, h), chunks, icc=icc, exif=exif, xmp=xmp)
