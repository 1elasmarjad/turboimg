"""What every C codec object in Pillow has in common: `setimage`, `setfd`, `cleanup`, and the encoder's
two ways out. A codec subclasses one of these and writes `decode` or `encode`."""
from __future__ import annotations

import io
import os

from .pointers import Pinned

# Pillow's IMAGING_CODEC_* codes.
END, OVERRUN, BROKEN, UNKNOWN, CONFIG, MEMORY = 1, -1, -2, -3, -8, -9
_INT_MAX = 2**31 - 1
# What plugins ask for at a time. Pillow's 64 KB wakes the thread pool for a few rows at a time.
READ_BLOCK = 1 << 24


def at_hand(im, decoder):
    """turboimg's decoders can look at what a `BytesIO` still holds where it is, which saves a copy of the
    file. None when the loop in `ImageFile.load` has to read it."""
    fp = im.fp
    if type(fp) is not io.BytesIO or not getattr(decoder, "takes_views", False) or hasattr(im, "load_read"):
        return None
    at, whole = fp.tell(), fp.getvalue()
    return memoryview(whole)[at:fp.seek(0, os.SEEK_END)]


class _Codec:
    im = fd = None
    xoff = yoff = xsize = ysize = 0
    errcode = 0

    def _extents(self, im, extents):
        if extents is None:
            return 0, 0, im.xsize, im.ysize
        if not isinstance(extents, tuple) or len(extents) != 4 or not all(isinstance(e, int) for e in extents):
            raise ValueError("invalid extents")
        return extents

    def setfd(self, fd) -> None:
        self.fd = fd

    def cleanup(self) -> None:
        pass


class Decoder(_Codec):
    pulls_fd = False
    takes_views = False  # whether `decode` takes any bytes-like object; see `at_hand`

    def setimage(self, im, extents=None) -> None:
        x0, y0, x1, y1 = self._extents(im, extents)
        if x0 < 0 or y0 < 0 or x1 <= x0 or y1 <= y0 or x1 > im.xsize or y1 > im.ysize:
            raise ValueError("tile cannot extend outside image")
        if self.im is not None:
            raise ValueError("decoder already has an image")
        self.im = im
        self.xoff, self.yoff, self.xsize, self.ysize = x0, y0, x1 - x0, y1 - y0
        self.ready()

    def ready(self) -> None:
        """Runs once the image and extents are known."""


class Encoder(_Codec):
    pushes_fd = False

    def setimage(self, im, extents=None) -> None:
        x0, y0, x1, y1 = self._extents(im, extents)
        if im.xsize == 0 or im.ysize == 0:
            raise ValueError("cannot write empty image")
        if x0 < 0 or y0 < 0 or x1 <= x0 or y1 <= y0 or x1 > im.xsize or y1 > im.ysize:
            raise SystemError("tile cannot extend outside image")
        self.im = im
        self.xoff, self.yoff, self.xsize, self.ysize = x0, y0, x1 - x0, y1 - y0
        self.ready()

    def ready(self) -> None:
        """Runs once the image and extents are known."""

    def encode_to_pyfd(self):
        return 0, CONFIG

    def encode_to_file(self, fh: int, bufsize: int = 16384) -> int:
        while True:
            _, errcode, data = self.encode(bufsize)
            view = memoryview(data)
            while view:
                view = view[os.write(fh, view):]
            if errcode:
                return errcode


class WholeEncoder(Encoder):
    """For an encoder that produces the whole file at once. Hands it out in the pieces Pillow would."""

    _out = None
    _at = 0

    def produce(self, bufsize: int):
        """All the output, as something `memoryview` takes. May set a negative `errcode`."""
        raise NotImplementedError

    def parts(self, bufsize: int):
        """The same as `produce`, for formats that make the output in more than one buffer."""
        return (self.produce(bufsize),)

    def encode_to_memory(self, fp, bufsize: int = 16384) -> int:
        """All of it into a `BytesIO`, which copies what it is given and shows nobody the pieces."""
        parts = self.parts(bufsize)
        if self.errcode < 0:
            return self.errcode
        for part in parts:
            fp.write(part)
        self.errcode = END
        return END

    def piece(self, bufsize: int) -> int:
        return bufsize

    def encode(self, bufsize: int = 16384):
        if self._out is None:
            self._out = memoryview(self.produce(bufsize))
            if self.errcode < 0:
                return 0, self.errcode, b""
        piece = self._out[self._at:self._at + self.piece(bufsize)]
        self._at += len(piece)
        if self._at >= len(self._out):
            self.errcode = END
        return len(piece), self.errcode, bytes(piece)

    def encode_to_file(self, fh: int, bufsize: int = 16384) -> int:
        if self._out is None:
            self._out = memoryview(self.produce(bufsize))
            if self.errcode < 0:
                return self.errcode
        view = self._out[self._at:]
        while view:
            view = view[os.write(fh, view):]
        self.errcode = END
        return END


def packed_rows(codec, rawmode: str):
    """The codec's part of its image as packed rows: address, bytes from one row to the next, bytes per
    row, and an object to keep alive. Modes that store what the file wants need no copy."""
    im = codec.im
    if im.mode in ("L", "P") and rawmode in ("L", "P"):
        return im.buf.ptr + codec.yoff * im.linesize + codec.xoff, im.linesize, codec.xsize, im.buf
    from .buffers import Buffer
    from .native import check, lib
    from .raw import find_packer

    op, bits = find_packer(im.mode, rawmode)
    w, h, line, px = codec.xsize, codec.ysize, im.linesize, im.pixelsize
    row = (w * bits + 7) // 8
    out = Buffer(row * h)
    check(lib.ti_pack(
        op, im.buf.ptr + codec.yoff * line + codec.xoff * px, (h - 1) * line + w * px, line, out.ptr, row * h, row, w, h, 0))
    return out.ptr, row, row, out


def address(data) -> tuple[int, int, object]:
    """Pointer and length of any bytes-like object, and what must stay alive while C reads it."""
    pin = Pinned(data)
    return pin.ptr, pin.nbytes, pin
