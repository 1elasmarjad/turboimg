"""What every C codec object in Pillow has in common: `setimage`, `setfd`, `cleanup`, and the encoder's
two ways out. A codec subclasses one of these and writes `decode` or `encode`."""
from __future__ import annotations

import os

# Pillow's IMAGING_CODEC_* codes.
END, OVERRUN, BROKEN, UNKNOWN, CONFIG, MEMORY = 1, -1, -2, -3, -8, -9
_INT_MAX = 2**31 - 1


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

    def produce(self):
        """All the output, as something `memoryview` takes. May set `errcode`."""
        raise NotImplementedError

    def encode(self, bufsize: int = 16384):
        if self._out is None:
            self._out = memoryview(self.produce())
            if self.errcode < 0:
                return 0, self.errcode, b""
        piece = self._out[self._at:self._at + bufsize]
        self._at += len(piece)
        if self._at >= len(self._out):
            self.errcode = END
        return len(piece), self.errcode, bytes(piece)

    def encode_to_file(self, fh: int, bufsize: int = 16384) -> int:
        if self._out is None:
            self._out = memoryview(self.produce())
            if self.errcode < 0:
                return self.errcode
        view = self._out[self._at:]
        while view:
            view = view[os.write(fh, view):]
        self.errcode = END
        return END


def address(data) -> tuple[int, int, object]:
    """Pointer and length of any bytes-like object, and what must stay alive while C reads it."""
    import ctypes

    if type(data) is not bytes:
        view = memoryview(data)
        n = view.nbytes
        if not view.readonly and view.contiguous and n:
            c = (ctypes.c_char * n).from_buffer(view)
            return ctypes.addressof(c), n, c
        data = view.tobytes()
    return ctypes.cast(ctypes.c_char_p(data), ctypes.c_void_p).value or 0, len(data), data
