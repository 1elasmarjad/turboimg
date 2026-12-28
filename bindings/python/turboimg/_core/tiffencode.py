"""`libtiff_encoder`: checks and stores the tags the way Pillow's `encode.c` and libtiff do, lets the engine
compress the strips, and lays out the file as libtiff would."""
from __future__ import annotations

import ctypes
import os
import struct
from operator import index

from . import tiffjpegwrite
from . import tiffwrite as tw
from .buffers import Buffer
from .codec import BROKEN, CONFIG, END, MEMORY, WholeEncoder, packed_rows
from .native import BAD_ARG, UNSUPPORTED, check, lib
from .raw import find_packer
from .tiffwrite import ASCII, BYTE, DOUBLE, FLOAT, IFD, LONG, LONG8, RATIONAL, SBYTE, SHORT, SLONG, SRATIONAL, SSHORT, UNDEFINED

_CORE = {256, 257, 258, 259, 262, 263, 266, 269, 274, 277, 278, 280, 281, 282, 283, 284, 286, 287, 296, 297, 301, 320, 321, 330,
         333, 338, 339, 340, 341, 530, 531, 532, 32995, 32996, 32997, 32998, 65537}
_CHECKED = {301, 320, 530, 532}  # core tags whose values must fit libtiff's definition
_ENGINE = {1, 2, 3, 4, 5, 8, 32771, 32773, 32946}
_PREDICTS = {5, 8, 32946, 34925, 50000}
_BIG = {5, 7, 8, 32946, 34887, 34925, 50000, 50001, 50002}  # libtiff allows for these to grow tenfold

_ARGS = {t: 1 for t in (BYTE, SBYTE, UNDEFINED, SHORT, SSHORT, LONG, SLONG, IFD)}
_ARGS.update({t: 2 for t in (LONG8, tw.SLONG8, tw.IFD8)})
_ARGS.update({t: 3 for t in (FLOAT, DOUBLE, RATIONAL, SRATIONAL)})
_ARGS[ASCII] = 4


def _fits(field, kind, many, n) -> bool:
    """`tiff_field_matches`: whether a value of this shape is what libtiff will read."""
    _, own, writes, passes = field
    if own == ASCII and not passes:
        return not many and kind == ASCII
    if not many:
        return not passes and writes == 1 and kind in _ARGS and _ARGS[kind] == _ARGS.get(own)
    if kind not in tw.SIZES or tw.SIZES[kind] != tw.SIZES.get(own):
        return False
    return passes or (writes > 1 and n == writes)


class LibTiffEncoder(WholeEncoder):
    def __init__(self, mode, rawmode, fp, filename, tags, types):
        if not isinstance(tags, list) or not all(isinstance(t, tuple) and len(t) == 2 for t in tags):
            raise ValueError("Invalid tags list")
        if not isinstance(types, dict):
            raise ValueError("Invalid types dictionary")
        found = find_packer(mode, rawmode)
        if found is None:
            raise SystemError(f"No packer found from {mode} to {rawmode}")
        self.bits = found[1]
        self.mode, self.rawmode, self.fp = mode, rawmode, int(fp)
        self.tags = tw.Tags()
        self.depth = 1
        for tag, value in tags:
            if not self._set(index(tag), value, types):
                raise RuntimeError("Error setting from dictionary")

    def _set(self, tag, value, types) -> bool:
        core, t = tag in _CORE, self.tags
        kind, field = 0, None
        if not core or tag in _CHECKED:
            field = t.find(tag)
            if field:
                kind = field[1]
        if not core and 1 <= types.get(tag, 0) <= LONG8:
            kind = types[tag]
        many = isinstance(value, tuple)
        if many and not value:
            return True
        first = value[0] if many else value
        if not kind:
            if isinstance(first, int):
                kind = LONG
            elif isinstance(first, float):
                kind = FLOAT if many else DOUBLE
            elif isinstance(first, bytes) and not many:
                kind = ASCII
        many = many or kind in (BYTE, UNDEFINED)
        if not core:
            t.define(tag, kind, many)
        if field:
            n = len(value) if isinstance(value, (tuple, bytes)) else 0
            special = many and kind == SHORT and (
                tag == 320 and 1 <= self.depth <= 16 and n == 3 << self.depth or tag == 530 and n == 2)
            if not special and not _fits(field, kind, many, n):
                raise ValueError("Tag value does not match libtiff field definition")
        passes = field[3] if field else True
        if kind in (BYTE, UNDEFINED) or tag == 333:
            if not isinstance(value, bytes):
                raise ValueError("Incorrect tag value type")
            return t.set_array(tag, kind, value, len(value), passes)
        if many:
            code = tw.CODES.get(kind)
            if code is None or kind in (IFD, LONG8):
                return False
            if code in "fd":
                numbers = [tw.as_float(float(v)) if code == "f" else float(v) for v in value]
            else:
                numbers = [tw.as_int(code, index(v)) for v in value]
            return t.set_array(tag, kind, struct.pack(f"<{len(numbers)}{code}", *numbers), len(numbers), passes)
        if tag == 258:
            self.depth = index(value)
        if kind == ASCII:
            if not isinstance(value, bytes):
                raise ValueError("Incorrect tag value type")
            own = t.find(tag)
            return own is not None and own[1] == ASCII and t.set_scalar(tag, kind, value)
        if kind in (FLOAT, DOUBLE, RATIONAL, SRATIONAL):
            return t.set_scalar(tag, kind, float(value))
        code = tw.CODES.get(kind)
        return code is not None and t.set_scalar(tag, kind, tw.as_int(code, index(value)))

    def _scanline(self) -> int:
        """`TIFFScanlineSize`: what libtiff takes from each packed row. 0 when it gives up."""
        t = self.tags
        w, bits, spp = t.get(256, 0), t.get(258, 1), t.get(277, 1)
        if t.get(284, 1) != 1:
            return (w * bits + 7) // 8
        if t.get(262, 0) == 6 and spp == 3:
            hs, vs = t.get(530, (2, 2))
            if hs not in (1, 2, 4) or vs not in (1, 2, 4):
                return 0
            return ((w + hs - 1) // hs * (hs * vs + 2) * bits + 7) // 8 // vs
        return (w * bits * spp + 7) // 8

    def _strips(self, row, rows, per):
        """Compresses the image. Returns something to slice bytes from and the size of each strip."""
        t = self.tags
        compression, bits = t.compression, t.get(258, 1)
        if compression == 7:
            return tiffjpegwrite.strips(self, row, rows, per)
        spp = t.get(277, 1) if t.get(284, 1) == 1 else 1
        fax = compression in (2, 3, 4, 32771)
        if fax and (bits != 1 or spp != 1 or row < (t.get(256, 0) + 7) // 8):
            return None
        foreign = compression not in _ENGINE
        if foreign and compression not in (34925, 50000):
            return None
        ptr, stride, have, keep = packed_rows(self, self.rawmode)
        density = t.get(283, 0.0) * (tw.as_float(2.54) if t.get(296, 2) == 3 else 1)
        words = (ctypes.c_uint64 * 13)(
            row, rows, per, t.get(256, 0), 1 if foreign else 8 if compression == 32946 else compression, 0, bits, spp,
            t.get(317, 1) if compression in _PREDICTS else 1, not foreign and t.get(266, 1) == 2,
            t.get(292 if compression == 3 else 293, 0), 4 if tw.as_float(density) > 150 else 2, t.get(339, 1) == 3)
        size = lib.ti_tiff_encode_size(words, 13)
        if not size:
            return None
        n = (rows + per - 1) // per
        sizes, out = (ctypes.c_uint64 * n)(), Buffer(size)
        status = lib.ti_tiff_encode(ptr, stride * (rows - 1) + max(have, row), stride, words, 13, sizes, n, out.ptr, size)
        del keep
        if status in (UNSUPPORTED, BAD_ARG):
            return None
        check(status)
        view = memoryview((ctypes.c_char * size).from_address(out.ptr)).cast("B")
        self._keep = out
        if foreign:
            return self._foreign(view, sizes)
        return view[:sum(sizes)], list(sizes)

    def _foreign(self, view, sizes):
        """LZMA and Zstandard, from the standard library with libtiff's settings."""
        if self.tags.compression == 34925:
            import lzma

            depth = self.tags.get(258, 1)
            chain = [{"id": lzma.FILTER_DELTA, "dist": 1 if depth % 8 else depth // 8}, {"id": lzma.FILTER_LZMA2, "preset": 6}]

            def press(data):
                c = lzma.LZMACompressor(lzma.FORMAT_XZ, lzma.CHECK_NONE, filters=chain)
                return c.compress(data) + c.flush()
        else:
            from compression import zstd

            def press(data):
                c = zstd.ZstdCompressor(level=9)
                return c.compress(data) + c.flush()
        parts, at = [], 0
        for n in sizes:
            part = press(view[at:at + n])
            parts.append(part.translate(_REVERSED) if self.tags.get(266, 1) == 2 else part)
            at += n
        return b"".join(parts), [len(p) for p in parts]

    def _pieces(self, end: int):
        """The file as (header, strips, directory), with strips at offset `end`. None after an error."""
        t = self.tags
        row = self._scanline()
        if row > (self.xsize * self.bits + 7) // 8:
            self.errcode = CONFIG
            return None
        rows, planes = self.ysize, t.get(277, 1) if t.get(284, 1) == 2 else 1
        length, asked = t.get(257, 0), t.get(278, 0xFFFFFFFF)
        self.errcode = BROKEN
        if not row or 256 not in t.known or (length < rows and t.get(284, 1) == 2):
            return None
        length = t.known[257] = max(length, rows)
        got = self._strips(row, rows, min(asked, rows))
        if got is None:
            return None
        data, sizes = got
        count = (length + asked - 1) // asked * planes
        offsets, at = [], end
        for n in sizes:
            offsets.append(at)
            at += n
        idle = (0,) * (count - len(sizes))
        strip = row * min(asked, length)
        if count > 1 and (strip <= 0xFFFF if t.compression == 1 else t.compression in _BIG and strip < 0xFFFF // 10):
            t.known[279] = SHORT, count, struct.pack(f"<{count}H", *sizes, *idle)
        else:
            t.known[279] = LONG, count, struct.pack(f"<{count}I", *sizes, *idle)
        self.errcode = MEMORY
        if at >= 1 << 32:
            return None
        t.known[273] = LONG, count, struct.pack(f"<{count}I", *offsets, *idle)
        t.known.setdefault(259, 1)
        if t.compression == 7 and t.get(262, 0) == 6:
            t.known.setdefault(532, (0.0, 255.0, 128.0, 255.0, 128.0, 255.0))
        pad = at & 1
        tail = t.serialize(at + pad)
        if tail is None:
            return None
        self.errcode = 0
        return b"II*\0" + struct.pack("<I", at + pad), data, bytes(pad) + tail

    def produce(self, bufsize):
        pieces = self._pieces(8)
        return b"" if pieces is None else b"".join(pieces)

    def encode(self, bufsize=16384):
        if not self.fp:
            return super().encode(bufsize)
        end = max(8, os.lseek(self.fp, 0, os.SEEK_END))
        pieces = self._pieces(end)
        if pieces is None:
            return 0, self.errcode, b""
        head, data, tail = pieces
        os.lseek(self.fp, 0, os.SEEK_SET)
        _write(self.fp, head)
        os.lseek(self.fp, end, os.SEEK_SET)
        _write(self.fp, data)
        _write(self.fp, tail)
        self.errcode = END
        return 0, END, b""


def _write(fd, data):
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view):]


_REVERSED = bytes(int(f"{i:08b}"[::-1], 2) for i in range(256))


def install(cls, module) -> None:
    module.libtiff_encoder = LibTiffEncoder
