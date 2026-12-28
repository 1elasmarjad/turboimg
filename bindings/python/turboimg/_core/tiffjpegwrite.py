"""JPEG strips for the TIFF writer. libtiff puts the tables of all strips in one tag and has libjpeg write
each strip without them; the engine writes whole files, so the tables are taken out here."""
from __future__ import annotations

import ctypes
from types import SimpleNamespace

from .buffers import Buffer
from .jpeg import ImagingEncoder
from .native import check, lib
from .raw import find_unpacker
from .tiffjpeg import _workers

_GREY, _KEEP, _YCC, _FOUR, _PAIR = 1, 3, 4, 5, 7  # what the engine calls its inputs
_LUMA = (16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55, 14, 13, 16, 24, 40, 57, 69, 56, 14, 17, 22, 29, 51, 87,
         80, 62, 18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64, 81, 104, 113, 92, 49, 64, 78, 87, 103, 121, 120, 101, 72, 92,
         95, 98, 112, 100, 103, 99)
_CHROMA = (17, 18, 24, 47, 99, 99, 99, 99, 18, 21, 26, 66, 99, 99, 99, 99, 24, 26, 56, 99, 99, 99, 99, 99, 47, 66) + (99,) * 38


def _quantisers(quality: int, colour: bool):
    """libtiff lets poor qualities go past 8 bits an entry, which Pillow's own JPEG writer doesn't."""
    q = max(1, min(100, quality))
    percent = 5000 // q if q < 50 else 200 - q * 2
    values = [max(1, min(32767, (v * percent + 50) // 100)) for t in (_LUMA, _CHROMA)[:1 + colour] for v in t]
    return (ctypes.c_uint16 * len(values))(*values)


def _segments(data: bytes):
    """(code, start, end) of each marker segment before the scan's data."""
    at = 2
    while True:
        code, end = data[at + 1], at + 2 + (data[at + 2] << 8 | data[at + 3])
        yield code, at, end
        if code == 0xDA:
            return
        at = end


def _encoder(space, tables, stream):
    e = ImagingEncoder("L", "L", quality=-1, streamtype=stream, subsampling=0)
    e.options[0], e.options[3], e.tables = space, len(tables) // 64, tables
    return e


def _tables(space, tables) -> bytes:
    e = _encoder(space, tables, 1)
    spot = Buffer(4)
    e.im, e.box = SimpleNamespace(buf=spot, linesize=4, pixelsize=4), (0, 0, 1, 1)
    data = e.encode()[2][:-2] + b"\xff\xda\0\0"  # a scan in place of the end marker, to stop at
    keep = 1 + (space == _YCC)
    kept = [data[a:b] for code, a, b in _segments(data) if code in (0xDB, 0xC4) and data[a + 4] & 15 < keep]
    return b"\xff\xd8" + b"".join(kept) + b"\xff\xd9"


def _bare(data: bytes, ids) -> bytes:
    """A strip without tables or application segments. `ids` replaces the components' names."""
    out = [b"\xff\xd8"]
    end = 2
    for code, a, end in _segments(data):
        part = bytearray(data[a:end])
        if code in (0xC0, 0xC1, 0xDA):
            first, step = (10, 3) if code != 0xDA else (5, 2)
            if ids:
                part[first:first + step * len(ids)] = b"".join(
                    bytes((i,)) + part[first + step * k + 1:first + step * (k + 1)] for k, i in enumerate(ids))
            out.append(bytes(part))
    out.append(data[end:])
    return b"".join(out)


def strips(codec, row: int, rows: int, per: int):
    """What `LibTiffEncoder._strips` returns, for JPEG. None for whatever libtiff or the engine refuses."""
    from .codec import MEMORY, packed_rows

    t, w = codec.tags, codec.xsize
    photo, spp, sampling = t.get(262, 0), t.get(277, 1), t.get(530, (2, 2)) if t.get(262, 0) == 6 else (1, 1)
    if t.get(284, 1) != 1:
        spp = 1
    if sampling != (1, 1):  # libtiff waits for rows with the chroma thinned out, and Pillow sends whole ones
        codec.errcode = MEMORY
        return None
    if t.get(258, 1) != 8 or photo in (3, 4) or w != t.get(256, 0) or row != w * spp:
        return None
    if (per < rows and per % 8) or w > 65500 or per > 65500:
        return None
    space = {1: _GREY, 2: _PAIR, 3: _YCC if photo == 6 else _KEEP, 4: _FOUR}.get(spp)
    if space is None:
        return None
    named = t.get(284, 1) == 1 and (photo in (0, 1) and spp == 1 or photo == 2 and spp == 3 or photo == 5 and spp == 4 or photo == 6)
    ptr, stride, _, keep = packed_rows(codec, codec.rawmode)
    px = spp
    if spp == 3:  # the engine reads four bytes per pixel
        px, wide = 4, Buffer(w * 4 * rows)
        check(lib.ti_unpack(find_unpacker("RGB", "RGB")[0], ptr, stride * (rows - 1) + row, stride, wide.ptr, w * 4 * rows, w * 4,
                            w, rows, 0))
        ptr, stride, keep = wide.ptr, w * 4, wide
    elif spp == 2:
        pairs, wide = ctypes.string_at(ptr, row * rows), bytearray(w * 4 * rows)
        wide[::4], wide[1::4] = pairs[::2], pairs[1::2]
        keep = (ctypes.c_char * len(wide)).from_buffer(wide)
        px, ptr, stride = 4, ctypes.addressof(keep), w * 4
    tables = _quantisers(getattr(t, "quality", 75), photo == 6)
    if t.known.get(347, bytes(8))[:8] == bytes(8):
        t.known[347] = _tables(_YCC if photo == 6 else space, tables)
    im = SimpleNamespace(buf=SimpleNamespace(ptr=ptr), linesize=stride, pixelsize=px)

    def one(y):
        e = _encoder(space, tables, 2)
        e.im, e.box = im, (0, y, w, min(y + per, rows))
        _, status, data = e.encode()
        return _bare(data, None if named else range(spp)) if status == 1 else None

    starts = range(0, rows, per)
    parts = list(_workers().map(one, starts)) if len(starts) > 1 else [one(0)]
    del keep
    if None in parts:
        return None
    return b"".join(parts), [len(p) for p in parts]
