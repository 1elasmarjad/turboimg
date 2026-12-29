"""jpeg2k_decoder, jpeg2k_encoder: Pillow's codec objects over one-call engine functions."""
from __future__ import annotations

import ctypes
import math
import struct
from array import array

from .buffers import Buffer
from .jpeg import BROKEN, _extents
from .native import BAD_MODE, MALFORMED, TOO_SMALL, check, lib

_KINDS = ("j2k", "jp2")
_MODES = {"L": 0, "P": 1, "PA": 2, "I;16": 3, "I;16B": 3, "LA": 4, "RGB": 5, "RGBA": 6, "CMYK": 7}
_SAVE_MODES = {"L": 0, "I;16": 3, "I;16B": 3, "LA": 4, "RGB": 5, "RGBA": 6, "CMYK": 7, "YCbCr": 8}
_CHANNELS = {0: 1, 3: 2, 4: 2, 5: 3, 6: 4, 7: 4, 8: 3}
_ORDERS = ("LRCP", "RLCP", "RPCL", "PCRL", "CPRL")
_FILMS = ("no", "cinema2k-24", "cinema2k-48", "cinema4k-24")
_COMMENT = b"Created by OpenJPEG version 2.5.4"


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


def _int(value) -> int:
    """`value` cut to a C int."""
    return (int(value) + 0x80000000 & 0xFFFFFFFF) - 0x80000000


def _pair(value) -> tuple[int, int]:
    """Two sizes, or zeros when `value` isn't a pair. Pillow counts negative ones as 0."""
    if not isinstance(value, tuple) or len(value) != 2:
        return 0, 0
    return max(0, _int(value[0])), max(0, _int(value[1]))


def _power(decibels: float) -> float:
    """How many times smaller than the greatest possible one an error of so many dB is."""
    try:
        return math.pow(10.0, struct.unpack("f", struct.pack("f", decibels / 10))[0])
    except OverflowError:
        return math.inf


class ImagingEncoder:
    """Writes the whole file by itself."""

    pushes_fd = True

    def __init__(
        self, mode, format, offset=None, tile_offset=None, tile_size=None, quality_mode="rates", quality_layers=None,
        num_resolutions=0, cblk_size=None, precinct_size=None, irreversible=False, progression="LRCP", cinema_mode="no",
        mct=0, sgnd=0, fd=-1, comment=None, plt=False,
    ):
        if format not in _KINDS:
            raise ValueError("unknown codec format")
        if progression not in _ORDERS:
            raise ValueError("unknown progression")
        if cinema_mode not in _FILMS:
            raise ValueError("unknown cinema mode")
        (ox, oy), (tx, ty), (tw, th) = _pair(offset), _pair(tile_offset), _pair(tile_size)
        if tw and th:
            if tx <= ox - tw or ty <= oy - th:
                raise ValueError("JPEG 2000 tile offset too small; top left tile must intersect image area")
            if tx > ox or ty > oy:
                raise ValueError("JPEG 2000 tile offset too large to cover image area")
        if isinstance(comment, str):
            comment = comment.encode()
        if comment and len(comment) >= 65532:
            raise ValueError("JPEG 2000 comment is too long")
        self.comment = bytes(comment).split(b"\0")[0] if comment else _COMMENT
        self.layers = array("f")
        in_db = 0
        if quality_layers and hasattr(quality_layers, "__getitem__"):
            in_db = int(quality_mode == "dB")
            for i in range(min(len(quality_layers), 100)):
                try:
                    self.layers.append(quality_layers[i])
                except OverflowError:
                    self.layers.append(math.inf)
        self.boxed = _KINDS.index(format)
        self.options = array("q", (
            ox, oy, tx, ty, tw, th, in_db, _int(num_resolutions), *_pair(cblk_size), *_pair(precinct_size),
            bool(irreversible), _ORDERS.index(progression), _FILMS.index(cinema_mode), mct, bool(sgnd), bool(plt)))
        self.im = self.fd = None

    def setimage(self, im, box=None):
        if im.xsize == 0 or im.ysize == 0:
            raise ValueError("cannot write empty image")
        _extents(im, box, SystemError)
        self.im = im

    def setfd(self, fd):
        self.fd = fd

    def cleanup(self):
        self.fd = None

    def encode_to_pyfd(self):
        """Returns (bytes written, error code): one call does it all."""
        im, options, layers = self.im, self.options, self.layers
        mode = _SAVE_MODES.get(im.mode)
        if mode is None:
            return 0, BROKEN
        powers = array("d", map(_power, layers))
        channels = _CHANNELS[mode]
        room = im.xsize * im.ysize * channels * 9 // 8 + 65536
        length = array("Q", (0,))
        while True:
            out = Buffer(room)
            status = lib.ti_jpeg2k_encode(
                im.rptr, im.nbytes, im.xsize, im.ysize, im.linesize, mode, self.boxed, *options.buffer_info(),
                *layers.buffer_info(), *powers.buffer_info(), self.comment, len(self.comment), out.ptr, room, *length.buffer_info())
            if status != TOO_SMALL:
                break
            room = length[0]
        if status in (MALFORMED, BAD_MODE):
            return 0, BROKEN
        check(status)
        self.fd.write(memoryview((ctypes.c_char * length[0]).from_address(out.ptr)).cast("B"))
        return length[0], 1


def install(cls, module) -> None:
    module.jpeg2k_encoder = ImagingEncoder
    module.jpeg2k_decoder = ImagingDecoder
    module.jp2klib_version = "2.5.4"
