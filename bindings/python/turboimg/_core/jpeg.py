"""jpeg_decoder, jpeg_encoder: Pillow's codec objects over one-call engine functions.

libjpeg works through a file as it arrives. The engine wants all of it at once, so the decoder object
collects what it is fed and runs when the image can be complete.
"""
from __future__ import annotations

import ctypes
import mmap
import threading

from .native import MALFORMED, TOO_SMALL, TRUNCATED, UNSUPPORTED, check, lib

BROKEN = -2  # IMAGING_CODEC_BROKEN
_SPACES = {"L": 1, "RGB": 2, "YCbCr": 3, "CMYK": 4, "YCbCrK": 5}
_OUTS = {"L": 1, "RGB": 2, "RGBX": 2, "YCbCr": 3, "CMYK": 4, "CMYK;I": 5, "YCbCrK": 6}
# Mode and raw mode pairs the engine writes straight into the image.
_DIRECT = {("L", "L"), ("RGB", "RGB"), ("RGB", "RGBX"), ("RGBX", "RGBX"), ("RGBX", "RGB"), ("YCbCr", "YCbCr"),
           ("CMYK", "CMYK"), ("CMYK", "CMYK;I")}


class _Scratch:
    """Working memory, kept between calls. It comes from mmap because a decode reserves for the worst
    case and touches a fraction: pages nobody writes are never made."""

    KEEP = 96 << 20

    def __init__(self):
        self._free = []
        self._lock = threading.Lock()

    def take(self, n):
        with self._lock:
            if self._free:
                m = self._free.pop()
                if len(m) >= n:
                    return m
        return mmap.mmap(-1, max(n, 1 << 20))

    def give(self, m):
        if len(m) <= self.KEEP:
            with self._lock:
                if len(self._free) < 4:
                    self._free.append(m)


_scratch = _Scratch()


def _address(m) -> int:
    return ctypes.addressof(ctypes.c_char.from_buffer(m))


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
        self.scan = self.looked = 0  # where scan data starts, and how far it was searched for an end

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
        src = data if not self.parts else b"".join((*self.parts, data))
        self.parts = [src]
        if data and not self._worth_trying(src, len(data)):
            return len(data), 0
        status = self._run(src)
        if status == TRUNCATED:
            return len(data), 0
        self.parts = []
        if status in (MALFORMED, UNSUPPORTED):
            return -1, BROKEN
        check(status)
        return -1, 0

    def _worth_trying(self, src, new):
        """Whether the picture can be complete. That takes an end marker after the first scan header (a
        thumbnail in the metadata has one too), or a read that came up short: the file has no more."""
        if new % 65536:
            return True
        if not self.scan:
            info = (ctypes.c_uint64 * 8)()
            if lib.ti_jpeg_header(src, len(src), info, 8) == 1:
                self.scan = self.looked = info[6]
        at = self.looked
        self.looked = max(at, len(src) - 1)
        return self.scan == 0 or lib.ti_jpeg_end(src, len(src), at) != 0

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
            stride = w * (4 if self.out < 7 else info[2])
            target = ctypes.create_string_buffer(stride * h)
            ptr = ctypes.addressof(target)
        room = stride * (h - 1) + (im.xsize - x0) * im.pixelsize if self.direct else len(target)
        # The parallel decoder first; it hands anything unusual to the careful one, which keeps whole blocks.
        for careful in (info[3], 1):
            words, coefs = (0, info[5]) if careful else (info[4], 0)
            m = _scratch.take(words * 4 + coefs * 2)
            try:
                at = _address(m)
                status = lib.ti_jpeg_decode(
                    src, len(src), self.space, self.out, max(1, self.scale), 0 if self.draft else 1, whole, w, h, stride,
                    at, words, at, coefs, ptr, room)
            finally:
                _scratch.give(m)
            if status != TOO_SMALL:
                break
        if status == 1 and target is not None:
            self.raw.setimage(im, self.box)
            self.raw.decode(target.raw)
        return status


def install(cls, module) -> None:
    module.jpeg_decoder = ImagingDecoder
