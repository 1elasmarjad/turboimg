"""Zstandard strips of TIFF files. Python 3.14 brings the library Pillow uses, so files come out the same; older
ones get the engine's codec, whose files are just as valid but not the same bytes."""
from __future__ import annotations

import ctypes

from .buffers import Buffer
from .native import check, lib

try:
    from compression import zstd as _own
except ImportError:
    _own = None


def decompress(raw: bytes, want: int) -> bytes:
    """At most `want` bytes. Any exception means the data is damaged."""
    if _own is not None:
        return _own.ZstdDecompressor().decompress(raw, want)
    out, n = Buffer(want), ctypes.c_uint64()
    check(lib.ti_zstd_decode(raw, len(raw), out.unread(), want, ctypes.byref(n), 1))
    return ctypes.string_at(out.ptr, min(n.value, want))


def compress(data) -> bytes:
    if _own is not None:
        c = _own.ZstdCompressor(level=9)
        return c.compress(data) + c.flush()
    data = bytes(data)
    room, n = len(data) + len(data) // 128 + 1024, ctypes.c_uint64()  # stored blocks at worst
    out = Buffer(room)
    check(lib.ti_zstd_encode(data, len(data), out.unread(), room, ctypes.byref(n), 1))
    return ctypes.string_at(out.ptr, n.value)
