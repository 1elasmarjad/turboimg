"""jpeg2k_decoder, jpeg2k_encoder: Pillow's codec objects over one-call engine functions."""
from __future__ import annotations

from .jpeg import BROKEN, _extents
from .native import MALFORMED, check, lib

_KINDS = ("j2k", "jp2")
_MODES = {"L": 0, "P": 1, "PA": 2, "I;16": 3, "I;16B": 3, "LA": 4, "RGB": 5, "RGBA": 6, "CMYK": 7}


class ImagingDecoder:
    """Reads the whole file by itself. Tiles made before an error stay in the image, as in Pillow."""

    pulls_fd = True

    def __init__(self, mode, format, reduce=0, layers=0, fd=-1, length=-1):
        if format not in _KINDS:
            raise ValueError("unknown codec format")
        self.boxed, self.reduce, self.layers, self.length = _KINDS.index(format), reduce, layers, length
        self.im = self.fd = None

    def setimage(self, im, box=None):
        _extents(im, box, ValueError)
        if self.im is not None:
            raise ValueError("decoder already has an image")
        self.im = im

    def setfd(self, fd):
        self.fd = fd

    def cleanup(self):
        self.fd = None

    def decode(self, data):
        """Returns (-1, error code): one call does it all."""
        im = self.im
        mode = _MODES.get(im.mode)
        if len(data) or mode is None or not 0 <= self.reduce < 32:
            return -1, BROKEN
        src = self.fd.read()
        status = lib.ti_jpeg2k_decode(
            src, len(src), self.boxed, mode, self.reduce, self.layers & 0xFFFFFFFF, self.length,
            im.wptr(), im.nbytes, im.xsize, im.ysize, im.linesize)
        if status == MALFORMED:
            return -1, BROKEN
        check(status)
        return -1, 0


def install(cls, module) -> None:
    module.jpeg2k_decoder = ImagingDecoder
    module.jp2klib_version = "2.5.4"
