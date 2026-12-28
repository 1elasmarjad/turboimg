"""`libtiff_decoder`. The directory is read in `tiffdir.py`; the engine decodes strips and tiles.
Compressions the engine has no kernel for are undone here, chunk by chunk, and handed on as plain data."""
from __future__ import annotations

import ctypes
import mmap
import os

from .codec import BROKEN, MEMORY, Decoder
from .native import MALFORMED, UNSUPPORTED, check, lib
from .pointers import Pinned
from .raw import find_unpacker
from .tiffdir import JPEG, NONE, OJPEG, Broken, Directory, NoDirectory

_BAND, _BAND16 = 120, 128  # ops that fill one band, from 8 and from 16 bit samples
_ENGINE = {1, 2, 3, 4, 5, 8, 32771, 32773, 32946}
_PREDICTS = {5, 8, 32946, 34925, 50000}
_INT_MAX = 2**31 - 1
_LUMA = 0.299, 0.587, 0.114
_LEVELS = 0.0, 255.0, 128.0, 255.0, 128.0, 255.0


class _TooBig(Exception):
    """The codec's IMAGING_CODEC_MEMORY."""


class LibTiffDecoder(Decoder):
    def __init__(self, mode, rawmode, fp, ifdoffset):
        found = find_unpacker(mode, rawmode)
        if found is None:
            raise ValueError("unknown raw mode for given image mode")
        self.op, self.bits = found
        self.mode, self.rawmode, self.fp, self.offset = mode, rawmode, int(fp), ifdoffset

    def decode(self, data):
        """Always reports -1 bytes used: Pillow's way to stop `ImageFile.load`."""
        try:
            if self.fp:
                data = mmap.mmap(self.fp, 0, access=mmap.ACCESS_READ)
            view = memoryview(data)
            try:
                self._run(data, view)
            finally:
                view.release()
        except NoDirectory:
            pass
        except _TooBig:
            self.errcode = MEMORY
        except (Broken, OSError, ValueError):
            self.errcode = BROKEN
        return -1, self.errcode

    def _run(self, data, view):
        d = Directory(view, self.offset)
        if (d.width, d.height) != (self.xsize, self.ysize):
            raise Broken
        ycc = d.photometric == 6 and not (d.compression == JPEG and d.planar == 1)
        planes, ops = 1, [self.op, 0, 0, 0]
        im = self.im
        if ycc:
            if self.bits != 32 or d.bits != 8 or (d.spp != 3 and d.compression != OJPEG):
                raise Broken
            planes = 3 if d.planar == 2 else 1
        else:
            if d.planar == 2 and im.bands > 1:
                if d.bits not in (8, 16):
                    raise Broken
                planes = im.bands
                ops = [(_BAND if d.bits == 8 else _BAND16) + i for i in range(4)]
            self._sizes(d, planes)
        if d.compression == JPEG:
            from .tiffjpeg import decode_jpeg

            return decode_jpeg(self, d, planes, ops)
        keep = None
        if d.compression == OJPEG:
            from .tiffjpeg import undo_ojpeg

            if not ycc or d.planar == 2:
                raise Broken
            data, keep = undo_ojpeg(d, view)
            d.compression, d.subsampling, d.tiled, d.fill_order = NONE, (1, 1), False, 1
            d.cw, d.ch, d.across, d.down = d.width, d.height, 1, 1
            d.offsets, d.counts = (0,), (len(data),)
        row = d.scanline(d.cw)
        hs = vs = 0
        levels = (ctypes.c_float * 9)()
        if ycc:
            hs, vs = d.subsampling
            if (hs, vs) not in ((4, 4), (4, 2), (4, 1), (2, 2), (2, 1), (1, 2), (1, 1)) or planes == 3 and hs * vs != 1:
                raise Broken
            levels[:] = _numbers(d, 529, 3, _LUMA) + _numbers(d, 532, 6, _LEVELS)
        n = d.across * d.down
        offsets, counts = d.offsets[:n * planes], d.counts[:n * planes]
        compression = d.compression
        reverse = d.fill_order == 2
        if compression not in _ENGINE:
            joined, offsets, counts = undo_foreign(d, view, offsets, counts, row, planes)
            data, compression, reverse = joined, NONE, False
        spots = (ctypes.c_uint64 * (2 * n * planes))()
        spots[::2] = offsets
        size = row * d.ch
        limit = size * 10 + 4096
        # libtiff reads no more than this of a strip that claims to be absurdly large.
        spots[1::2] = [min(c, limit) if c > 1 << 20 and size and (c - 4096) // 10 > size else c for c in counts]
        predictor = d.predictor if d.compression in _PREDICTS else 1
        premultiplied = planes > 3 and self.im.mode == "RGBA" and d.extra and d.extra[0] in (0, 1)
        plan = (ctypes.c_uint64 * 26)(
            d.width, d.height, d.cw, d.ch, d.tiled, planes, d.across, d.down, 8 if compression == 32946 else compression,
            d.bits, d.spp if d.planar == 1 else 1, predictor, d.swap, reverse, row, d.float, d.fax_options,
            im.pixelsize, *ops, bool(premultiplied), hs, vs, 0)
        pin = Pinned(data)
        status = lib.ti_tiff_decode(
            pin.ptr, pin.nbytes, spots, len(spots), plan, 26, levels, 9, im.wptr(), im.linesize * im.ysize, im.linesize)
        del pin, keep
        if status in (MALFORMED, UNSUPPORTED):
            raise Broken
        check(status)

    def _sizes(self, d, planes):
        """Pillow compares what libtiff will deliver with what its unpacker will read."""
        if d.tiled:
            row = d.scanline(d.cw)
            want = (d.cw * self.bits // planes + 7) // 8
            if max(row * d.ch + 1, d.cw, d.ch) > _INT_MAX:
                raise _TooBig
            if row * d.ch != want * d.ch:
                raise Broken
            return
        rows = d.rows_per_strip if d.rows_per_strip != 0xFFFFFFFF else d.height
        row = d.scanline(d.width)
        if max(rows, row * min(rows, d.height) + 1) > _INT_MAX:
            raise _TooBig
        want = (d.width * self.bits // planes + 7) // 8
        if row * min(rows, d.height) > want * rows or not row or want > row:
            raise Broken


def _numbers(d, tag, n, default):
    try:
        got = d.values(tag, n)
    except Broken:
        got = None
    return got if got and len(got) == n else default


def undo_foreign(d, view, offsets, counts, row, planes):
    """Decompresses every chunk with the standard library. Returns the plain bytes and where each chunk is."""
    if d.compression == 34925:
        import lzma

        def undo(raw, want):
            try:
                return lzma.LZMADecompressor().decompress(raw, want)
            except lzma.LZMAError:
                return _until_damage(lzma.LZMADecompressor(), raw, want)
    elif d.compression == 50000:
        from compression import zstd

        def undo(raw, want):
            return zstd.ZstdDecompressor().decompress(raw, want)
    else:
        if d.compression == 50001:  # Pillow's libtiff has no WebP either, and says so here
            os.write(2, b"tempfile.tif: WEBP compression support is not configured.\n")
        raise Broken
    per = d.across * d.down
    parts, spots, at = [], [], 0
    for i, (offset, count) in enumerate(zip(offsets, counts)):
        if not count or offset + count > len(view):
            raise Broken
        down = i % per // d.across
        rows = d.ch if d.tiled else min(d.ch, d.height - down * d.ch)
        raw = bytes(view[offset:offset + count])
        if d.fill_order == 2:
            raw = raw.translate(_REVERSED)
        try:
            out = undo(raw, rows * row)
        except Exception as e:  # each library has its own error for damaged data
            raise Broken from e
        if len(out) < rows * row:
            raise Broken
        parts.append(out[:rows * row])
        spots.append(at)
        at += rows * row
    return b"".join(parts), spots, [len(p) for p in parts]


def _until_damage(codec, raw, want):
    """What comes out before the damaged byte. libtiff never looks past the pixels it needs."""
    parts, have = [], 0
    try:
        for i in range(len(raw)):
            parts.append(codec.decompress(raw[i:i + 1]))
            have += len(parts[-1])
            if have >= want:
                break
    except Exception:
        pass
    return b"".join(parts)


_REVERSED = bytes(int(f"{i:08b}"[::-1], 2) for i in range(256))


def install(cls, module) -> None:
    module.libtiff_decoder = LibTiffDecoder
    module.libtiff_version = "LIBTIFF, Version 4.7.2"  # the one this follows; `features` cuts the number out
