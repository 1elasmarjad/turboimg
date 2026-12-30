"""jpeg_decoder, jpeg_encoder: Pillow's codec objects over one-call engine functions.

libjpeg works through a file as it arrives. The engine wants all of it at once, so the decoder object
collects what it is fed and runs when the image can be complete.
"""
from __future__ import annotations

import ctypes
import mmap
import os
import threading

from .native import MALFORMED, TOO_SMALL, TRUNCATED, UNSUPPORTED, check, lib

BROKEN = -2  # IMAGING_CODEC_BROKEN
CONFIG = -8  # IMAGING_CODEC_CONFIG
_SPACES = {"L": 1, "RGB": 2, "YCbCr": 3, "CMYK": 4, "YCbCrK": 5}
_OUTS = {"L": 1, "RGB": 2, "RGBX": 2, "YCbCr": 3, "CMYK": 4, "CMYK;I": 5, "YCbCrK": 6}
# Mode and raw mode pairs the engine writes straight into the image.
_DIRECT = {("L", "L"), ("RGB", "RGB"), ("RGB", "RGBX"), ("RGBX", "RGBX"), ("RGBX", "RGB"), ("YCbCr", "YCbCr"),
           ("CMYK", "CMYK"), ("CMYK", "CMYK;I")}


_PRIVATE = getattr(mmap, "MAP_PRIVATE", 0) | getattr(mmap, "MAP_ANONYMOUS", 0)


class _Memory(mmap.mmap):
    """`at` is its address."""


class _Scratch:
    """Working memory, kept between calls. It comes from mmap because a decode reserves for the worst
    case and touches a fraction: pages nobody writes are never made."""

    KEEP = 1 << 30

    def __init__(self):
        self._free = []
        self._lock = threading.Lock()

    def take(self, n):
        with self._lock:
            if self._free:
                m = self._free.pop()
                if len(m) >= n:
                    return m
        n = max(n, 1 << 20)
        # The default on Unix is shared memory, whose pages cost more to get.
        m = _Memory(-1, n, flags=_PRIVATE) if _PRIVATE else _Memory(-1, n)
        m.at = ctypes.addressof(ctypes.c_char.from_buffer(m))
        # Large pages would make every part a task never reaches real after all.
        if hasattr(mmap, "MADV_NOHUGEPAGE"):
            m.madvise(mmap.MADV_NOHUGEPAGE)
        return m

    def give(self, m):
        if len(m) <= self.KEEP:
            with self._lock:
                if len(self._free) < 4:
                    self._free.append(m)


_scratch = _Scratch()


def _address(m) -> int:
    return m.at


def _extents(im, box, error):
    if box is None:
        return 0, 0, im.xsize, im.ysize
    if not isinstance(box, tuple) or len(box) != 4 or not all(isinstance(v, int) for v in box):
        raise ValueError("invalid extents")
    x0, y0, x1, y1 = box
    if x0 < 0 or y0 < 0 or x1 <= x0 or y1 <= y0 or x1 > im.xsize or y1 > im.ysize:
        raise error("tile cannot extend outside image")
    return x0, y0, x1, y1


class ImagingDecoder:
    pulls_fd = False

    def __init__(self, mode, rawmode, jpegmode=None, scale=1, draft=0):
        self.mode, self.rawmode, self.scale, self.draft = mode, rawmode, scale, draft
        self.space = _SPACES.get(jpegmode or "", 0)
        self.out = _OUTS.get(rawmode, 7)
        self.direct = (mode, rawmode) in _DIRECT
        if not self.direct:
            # The raw codec knows every other layout, and refuses the pairs that don't exist.
            from .. import _imaging

            self.raw = _imaging.raw_decoder(mode, "RGBX" if rawmode == "RGB" else rawmode)
        self.im = None
        self.parts = []
        self.scan = 0  # where scan data starts

    def setimage(self, im, box=None):
        extents = _extents(im, box, ValueError)
        if self.im is not None:
            raise ValueError("decoder already has an image")
        self.im, self.box = im, extents

    def setfd(self, fd):
        self.fd = fd

    def cleanup(self):
        self.parts = []

    def decode(self, data):
        """Returns (bytes used, error code); -1 used means finished."""
        data = bytes(data)
        self.parts.append(data)
        if data and not self._worth_trying():
            return len(data), 0
        status = self._run(self._joined())
        if status == TRUNCATED:
            return len(data), 0
        self.parts = []
        if status in (MALFORMED, UNSUPPORTED):
            return -1, BROKEN
        check(status)
        return -1, 0

    def _joined(self):
        if len(self.parts) > 1:
            self.parts = [b"".join(self.parts)]
        return self.parts[0]

    def _worth_trying(self):
        """Whether the picture can be complete. That takes an end marker after the first scan header (a
        thumbnail in the metadata has one too), or a read that came up short: the file has no more."""
        data = self.parts[-1]
        if len(data) % 65536:
            return True
        if not self.scan:
            src = self._joined()
            info = (ctypes.c_uint64 * 8)()
            if lib.ti_jpeg_header(src, len(src), info, 8) == 1:
                self.scan = info[6]
            return self.scan == 0 or lib.ti_jpeg_end(src, len(src), self.scan) != 0
        # The marker may be split between two reads.
        return (self.parts[-2][-1:] == b"\xff" and data[0] == 0xD9) or lib.ti_jpeg_end(data, len(data), 0) != 0

    def _run(self, src):
        x0, y0, x1, y1 = self.box
        w, h, im = x1 - x0, y1 - y0, self.im
        info = (ctypes.c_uint64 * 8)()
        status = lib.ti_jpeg_header(src, len(src), info, 8)
        if status != 1:
            return status
        whole = self.direct and (w, h) == im.size
        if whole:
            ptr, stride, target = im.overwrite(), im.linesize, None
        elif self.direct:
            ptr, stride, target = im.wptr() + y0 * im.linesize + x0 * im.pixelsize, im.linesize, None
        else:
            stride = w * 4
            if self.out == 7:  # as many samples as the file has, in rows the raw codec reads: more can't fit
                stride = self.raw.row_bytes(w)
                if -(-info[0] // max(1, self.scale)) * info[2] > stride:
                    return MALFORMED
            target = ctypes.create_string_buffer(stride * h)
            ptr = ctypes.addressof(target)
        room = stride * (h - 1) + (im.xsize - x0) * im.pixelsize if self.direct else len(target)
        # The parallel decoder first; it hands anything unusual to the careful one, which keeps whole blocks.
        for careful in (info[4] == 0, True):
            words, layers, coefs = (0, 0, info[5]) if careful else (info[4], info[7], 0)
            words += words & 1
            m = _scratch.take(words * 4 + layers * 8 + coefs * 2)
            try:
                at = _address(m)
                status = lib.ti_jpeg_decode(
                    src, len(src), self.space, self.out, max(1, self.scale), 0 if self.draft else 1, whole, w, h, stride,
                    at, words, at + words * 4, layers, at, coefs, ptr, room)
            finally:
                _scratch.give(m)
            if status != TOO_SMALL:
                break
        if status == 1 and target is not None:
            self.raw.setimage(im, self.box)
            self.raw.decode(target.raw)
        return status


# What the engine calls the pairs of mode and raw mode it can store.
_STORES = {("L", "L"): 1, ("1", "L"): 1, ("RGB", "RGB"): 2, ("RGB", "RGBX"): 2, ("RGBX", "RGB"): 2, ("RGBX", "RGBX"): 2,
           ("YCbCr", "YCbCr"): 4, ("CMYK", "CMYK"): 5, ("CMYK", "CMYK;I"): 6}
_MOST_IN_MARKER = 65533


def _quantisers(tables):
    """The caller's tables as one array, or None."""
    if tables is None:
        return None
    if not isinstance(tables, (list, tuple)):
        raise ValueError("Invalid quantization tables")
    if not 1 <= len(tables) <= 4:
        raise ValueError("Not a valid number of quantization tables. Should be between 1 and 4.")
    out = []
    for t in tables:
        if not isinstance(t, (list, tuple)):
            raise ValueError("Invalid quantization tables")
        if len(t) != 64:
            raise ValueError("Invalid quantization table size")
        out += (min(v, 65535) for v in t)
    return (ctypes.c_uint16 * len(out))(*out)


def _segment(code, data):
    return b"" if not data else b"\xff" + bytes((code,)) + (len(data) + 2).to_bytes(2, "big") + data


class ImagingEncoder:
    """Pillow's encoder object. The whole file is made on the first call and handed over in one go."""

    pushes_fd = False

    def __init__(self, mode, rawmode, quality=0, progressive=0, smooth=0, optimize=0, keep_rgb=0, streamtype=0, dpi=(0, 0),
                 subsampling=-1, restart_marker_blocks=0, restart_marker_rows=0, qtables=None, comment=None, extra=b"",
                 exif=b""):
        space = _STORES.get((mode, rawmode))
        if space is None:
            raise SystemError(f"No packer found from {mode} to {rawmode}")
        self.tables = _quantisers(qtables)
        if keep_rgb and space == 2:
            space = 3
        comment = comment.encode() if isinstance(comment, str) else bytes(comment or b"")
        self.error = 0
        if space == 3 and subsampling not in (-1, 0):
            self.error = CONFIG
        elif len(comment) > _MOST_IN_MARKER or len(exif) > _MOST_IN_MARKER:
            self.error = BROKEN
        else:
            self.extra = _segment(0xE1, bytes(exif)) + (b"" if streamtype == 2 else bytes(extra)) + _segment(0xFE, comment)
        self.options = (ctypes.c_int32 * 12)(
            space, subsampling if 0 <= subsampling <= 2 else -1, quality, len(self.tables or ()) // 64, bool(optimize),
            bool(progressive), smooth, restart_marker_blocks, restart_marker_rows, *dpi, streamtype)
        self.im = None

    def setimage(self, im, box=None):
        if im.xsize == 0 or im.ysize == 0:
            raise ValueError("cannot write empty image")
        self.box = _extents(im, box, SystemError)
        self.im = im

    def setfd(self, fd):
        self.fd = fd

    def cleanup(self):
        pass

    def encode(self, bufsize=16384):
        """Returns (bytes made, error code, bytes)."""
        if self.error:
            return -1, self.error, b""
        out = []

        def make(n):
            out.append(_new_bytes(None, n))
            return id(out[0]) + _BYTES_AT

        status = self._run(make)
        return (-1, status, b"") if status < 0 else (len(out[0]), 1, out[0])

    def encode_to_pyfd(self):
        return 0, CONFIG

    def encode_to_file(self, fh, bufsize=16384):
        if self.error:
            return self.error
        got = []

        def make(n):
            got.extend((_scratch.take(n), n))
            return _address(got[0])

        try:
            status = self._run(make)
            if status > 0:
                with memoryview(got[0]) as whole, whole[: got[1]] as data:
                    done = 0
                    while done < len(data):
                        done += os.write(fh, data[done:])
        finally:
            if got:
                _scratch.give(got[0])
        return status

    def _run(self, make):
        """Encodes into the memory `make(length)` returns the address of. Returns 1 or a codec error."""
        x0, y0, x1, y1 = self.box
        w, h, im = x1 - x0, y1 - y0, self.im
        need, info = (ctypes.c_uint64 * 4)(), (ctypes.c_uint64 * 5)()
        tables, n = self.tables, len(self.tables or ())
        room = im.linesize * (h - 1) + w * im.pixelsize
        for level in range(5):
            status = lib.ti_jpeg_encode_need(w, h, self.options, 12, tables, n, len(self.extra), level, need, 4)
            if status == MALFORMED:
                return BROKEN
            check(status)
            sizes = [max(a, b) for a, b in zip(need, info[1:])]
            at = [0]
            for size, wide in zip(sizes, (4, 4, 8, 1)):
                at.append((at[-1] + size * wide + 63) & ~63)
            m = _scratch.take(at[-1])
            try:
                base = _address(m)
                status = lib.ti_jpeg_encode(
                    im.rptr + y0 * im.linesize + x0 * im.pixelsize, room, w, h, im.linesize, self.options, 12, tables, n,
                    self.extra, len(self.extra), base, sizes[0], base + at[1], sizes[1], base + at[2], sizes[2],
                    base + at[3], sizes[3], info, 5)
                if status == 1:
                    check(lib.ti_jpeg_join(base + at[2], sizes[2], base + at[3], sizes[3], make(info[0]), info[0]))
                    return 1
            finally:
                _scratch.give(m)
            if status != TOO_SMALL:
                break
        if status == MALFORMED:
            return BROKEN
        check(status)


# A bytes object the engine fills in before anyone else sees it.
_new_bytes = ctypes.pythonapi.PyBytes_FromStringAndSize
_new_bytes.restype = ctypes.py_object
_new_bytes.argtypes = (ctypes.c_void_p, ctypes.c_ssize_t)
_BYTES_AT = bytes.__basicsize__ - 1


def install(cls, module) -> None:
    module.jpeg_decoder = ImagingDecoder
    module.jpeg_encoder = ImagingEncoder
