"""Raw pixels in and out: `raw_decoder`, `raw_encoder`, and the one-shot forms `tobytes` and
`frombytes` use. The tables are Pillow's `unpackers[]` and `packers[]`; the kernels are in
`core/ops/unpack*.blood` and `core/ops/pack.blood`.
"""
from __future__ import annotations

import os
from ctypes import c_char
from operator import index

from .buffers import Buffer
from .image import ImagingCore
from .native import check, lib
from .pointers import Pinned, raw_bytes

INT_MAX = 2**31 - 1
END, CONFIG = 1, -8  # IMAGING_CODEC_*

_BAND, _BAND_I, _BAND16L, _BAND16B = 120, 124, 128, 132


def _bands(names: str, *forms: str) -> dict[str, tuple[int, int]]:
    """Raw modes that fill one band: `R`, `R;I`, `R;16L`, .."""
    base = {"": (_BAND, 8), ";I": (_BAND_I, 8), ";16L": (_BAND16L, 16), ";16B": (_BAND16B, 16), ";16N": (_BAND16L, 16)}
    return {name + form: (base[form][0] + i, base[form][1]) for i, name in enumerate(names) for form in ("", *forms)}


_RGB_COMMON = {
    "RGB": (42, 24), "RGB;L": (31, 24), "RGB;16B": (46, 48), "BGR": (43, 24), "RGB;15": (70, 16), "BGR;15": (71, 16),
    "RGB;4B": (77, 16), "BGR;5": (71, 16), "RGBX": (26, 32), "RGBX;L": (32, 32), "RGBX;16L": (55, 64),
    "RGBX;16B": (56, 64), "RGBX;16N": (55, 64), "RGBXX": (51, 40), "RGBXXX": (52, 48), "BGRX": (47, 32),
    "XRGB": (49, 32), "XBGR": (50, 32), "YCC;P": (79, 24),
}
_INT16 = {"16": (0, 16), "16S": (1, 16), "16B": (2, 16), "16BS": (3, 16), "16N": (0, 16), "16NS": (1, 16)}

# mode -> rawmode -> (op id in unpack.blood, bits a pixel)
UNPACKERS: dict[str, dict[str, tuple[int, int]]] = {
    "1": {"1": (1, 1), "1;I": (2, 1), "1;R": (3, 1), "1;IR": (4, 1), "1;8": (19, 8), "L": (19, 8)},
    "L": {
        "L;2": (5, 2), "L;2I": (6, 2), "L;2R": (7, 2), "L;2IR": (8, 2), "L;4": (9, 4), "L;4I": (10, 4), "L;4R": (11, 4),
        "L;4IR": (12, 4), "L": (24, 8), "L;I": (20, 8), "L;R": (21, 8), "L;16": (22, 16), "L;16B": (23, 16), "LX": (23, 16),
    },
    "LA": {"LA": (40, 16), "LA;L": (30, 16)},
    "La": {"La": (40, 16)},
    "P": {
        "P;1": (13, 1), "P;2": (14, 2), "P;2L": (16, 2), "P;4": (15, 4), "P;4L": (17, 4), "P": (24, 8), "P;R": (21, 8),
        "L": (24, 8), "PX": (23, 16),
    },
    "PA": {"PA": (40, 16), "PA;L": (30, 16), "LA": (40, 16)},
    "RGB": {
        **_RGB_COMMON, "RGB;R": (63, 24), "RGB;16L": (45, 48), "RGB;16N": (45, 48), "RGB;16": (75, 16), "BGR;16": (76, 16),
        "RGBA;L": (32, 32), "RGBA;15": (72, 16), "BGXR": (48, 32), "CMYK": (81, 32), **_bands("RGB", ";16L", ";16B", ";16N"),
    },
    "RGBA": {
        "LA": (40, 16), "LA;16B": (41, 32), "RGBA": (26, 32), "RGBAX": (51, 40), "RGBAXX": (52, 48), "RGBa": (64, 32),
        "RGBaX": (65, 40), "RGBaXX": (66, 48), "RGBa;16L": (67, 64), "RGBa;16B": (68, 64), "RGBa;16N": (67, 64),
        "BGR": (43, 24), "BGRa": (69, 32), "RGBA;I": (53, 32), "RGBA;L": (32, 32), "RGBA;15": (72, 16), "BGRA;15": (73, 16),
        "BGRA;15Z": (74, 16), "RGBA;4B": (78, 16), "RGBA;16L": (55, 64), "RGBA;16B": (56, 64), "RGBA;16N": (55, 64),
        "BGRA": (59, 32), "BGRA;16L": (60, 64), "BGRA;16B": (61, 64), "BGAR": (62, 32), "ARGB": (57, 32), "ABGR": (58, 32),
        "YCCA;P": (80, 32), **_bands("RGBA", ";16L", ";16B", ";16N"),
    },
    "RGBa": {"RGBa": (26, 32), "BGRa": (59, 32), "aRGB": (57, 32), "aBGR": (58, 32)},
    "RGBX": {**_RGB_COMMON, **_bands("RGBX")},
    "CMYK": {
        "CMYK": (26, 32), "CMYKX": (51, 40), "CMYKXX": (52, 48), "CMYK;I": (54, 32), "CMYK;L": (32, 32), "CMYK;16L": (55, 64),
        "CMYK;16B": (56, 64), "CMYK;16N": (55, 64), **_bands("CMYK", ";I"),
    },
    "YCbCr": {"YCbCr": (42, 24), "YCbCr;L": (31, 24), "YCbCrX": (26, 32), "YCbCrK": (26, 32)},
    "LAB": {"LAB": (44, 24), **_bands("LAB")},
    "HSV": {"HSV": (42, 24), **_bands("HSV")},
    "I": {
        "I": (26, 32), "I;8": (90, 8), "I;8S": (91, 8), **{"I;" + k: (92 + i, b) for k, (i, b) in _INT16.items()},
        "I;32": (26, 32), "I;32S": (26, 32), "I;32B": (28, 32), "I;32BS": (28, 32), "I;32N": (26, 32), "I;32NS": (26, 32),
    },
    "F": {
        "F": (26, 32), "F;8": (96, 8), "F;8S": (97, 8), **{"F;" + k: (98 + i, b) for k, (i, b) in _INT16.items()},
        "F;32": (102, 32), "F;32S": (103, 32), "F;32B": (104, 32), "F;32BS": (105, 32), "F;32N": (102, 32),
        "F;32NS": (103, 32), "F;32F": (26, 32), "F;32BF": (28, 32), "F;32NF": (26, 32), "F;64F": (106, 64),
        "F;64BF": (107, 64), "F;64NF": (106, 64),
    },
    "I;16": {"I;16": (25, 16), "I;16B": (27, 16), "I;16R": (29, 16), "I;16N": (25, 16), "I;12": (18, 12)},
    "I;16L": {"I;16L": (25, 16), "I;16N": (25, 16)},
    "I;16B": {"I;16B": (25, 16), "I;16N": (27, 16)},
    "I;16N": {"I;16N": (25, 16)},
}

_COPY4, _RGB24 = (12, 32), (31, 24)


def _pack_bands(names) -> dict[str, tuple[int, int]]:
    return {name: (20 + i, 8) for i, name in enumerate(names)}


# mode -> rawmode -> (op id in pack.blood, bits a pixel)
PACKERS: dict[str, dict[str, tuple[int, int]]] = {
    "1": {"1": (1, 1), "1;I": (2, 1), "1;R": (3, 1), "1;IR": (4, 1), "L": (5, 8)},
    "L": {"L": (10, 8), "L;1": (1, 1), "L;2": (6, 2), "L;4": (7, 4), "L;16": (8, 16), "L;16B": (9, 16)},
    "LA": {"LA": (30, 16), "LA;L": (16, 16)},
    "La": {"La": (30, 16)},
    "P": {"P;1": (1, 1), "P;2": (6, 2), "P;4": (7, 4), "P": (10, 8)},
    "PA": {"PA": (30, 16), "PA;L": (16, 16)},
    "RGB": {
        "RGB": _RGB24, "RGBX": _COPY4, "RGBA": _COPY4, "XRGB": (34, 32), "BGR": (32, 24), "BGRX": (35, 32),
        "XBGR": (36, 32), "RGB;L": (17, 24), **_pack_bands("RGB"),
    },
    "RGBA": {
        "RGBA": _COPY4, "RGBA;L": (18, 32), "RGB": _RGB24, "BGR": (32, 24), "BGRA": (37, 32), "ABGR": (38, 32),
        "BGRa": (39, 32), **_pack_bands("RGBA"),
    },
    "RGBa": {"RGBa": _COPY4, "BGRa": (37, 32), "aBGR": (38, 32)},
    "RGBX": {
        "RGBX": _COPY4, "RGBX;L": (18, 32), "RGB": _RGB24, "BGR": (32, 24), "BGRX": (35, 32), "XBGR": (36, 32),
        **_pack_bands("RGBX"),
    },
    "CMYK": {"CMYK": _COPY4, "CMYK;I": (13, 32), "CMYK;L": (18, 32), "RGB": (40, 24), **_pack_bands("CMYK")},
    "YCbCr": {"YCbCr": _RGB24, "YCbCr;L": (17, 24), "YCbCrX": _COPY4, "YCbCrK": _COPY4, **_pack_bands(("Y", "Cb", "Cr"))},
    "LAB": {"LAB": (33, 24), **_pack_bands("LAB")},
    "HSV": {"HSV": _RGB24, **_pack_bands("HSV")},
    "I": {"I": _COPY4, "I;16B": (15, 16), "I;32S": _COPY4, "I;32NS": _COPY4},
    "F": {"F": _COPY4, "F;32F": _COPY4, "F;32NF": _COPY4},
    "I;16": {"I;16": (11, 16), "I;16B": (14, 16), "I;16N": (11, 16)},
    "I;16L": {"I;16L": (11, 16), "I;16N": (11, 16)},
    "I;16B": {"I;16B": (11, 16), "I;16N": (14, 16)},
    "I;16N": {"I;16N": (11, 16)},
}


def find_unpacker(mode: str, rawmode: str) -> tuple[int, int] | None:
    """(op id, bits a pixel), or None when Pillow has no such pair."""
    return UNPACKERS.get(mode, {}).get(rawmode)


def find_packer(mode: str, rawmode: str) -> tuple[int, int] | None:
    return PACKERS.get(mode, {}).get(rawmode)


def row_bytes(rawmode: str, bits: int, width: int) -> int:
    if rawmode in ("P;2L", "P;4L"):  # whole bit planes, each padded to a byte
        return bits * ((width + 7) // 8)
    return (width * bits + 7) // 8


def tile_box(im, extents, error=ValueError) -> tuple[int, int, int, int]:
    """Checks a tile the way every Pillow codec does: `(x0, y0, x1, y1)`, or None for all of `im`."""
    if extents is None:
        extents = 0, 0, im.xsize, im.ysize
    elif not isinstance(extents, tuple) or len(extents) != 4 or not all(isinstance(e, int) for e in extents):
        raise ValueError("invalid extents")
    if error is SystemError and not (im.xsize and im.ysize):  # encoders say this one differently
        raise ValueError("cannot write empty image")
    x0, y0, x1, y1 = extents
    if x0 < 0 or y0 < 0 or x1 <= x0 or y1 <= y0 or x1 > im.xsize or y1 > im.ysize:
        raise error("tile cannot extend outside image")
    return extents


class RawDecoder:
    """Takes a file's bytes in any number of pieces, and writes whole rows as they complete."""

    pulls_fd = False
    takes_views = True

    def __init__(self, op: int, bits: int, rawmode: str, stride: int, ystep: int):
        self._op, self._bits, self._rawmode, self._stride, self._up = op, bits, rawmode, stride, ystep < 0
        self._im = None
        self._row = 0  # rows done
        self._skip = 0  # padding still to come before the next row
        self._errcode = 0

    def row_bytes(self, width: int) -> int:
        return row_bytes(self._rawmode, self._bits, width)

    def setimage(self, im, extents=None) -> None:
        x0, y0, x1, y1 = tile_box(im, extents)
        if self._im is not None:
            raise ValueError("decoder already has an image")
        self._im, self._box = im, (x0, y0, x1 - x0, y1 - y0)
        self._need = row_bytes(self._rawmode, self._bits, x1 - x0)
        # Bytes worth reading at once; see `ImageFile.load`.
        self.block = min((self._stride or self._need) * (y1 - y0), 1 << 26)

    def setfd(self, fd) -> None:
        self._fd = fd

    def cleanup(self) -> None:
        pass

    def decode(self, data) -> tuple[int, int]:
        need, stride = self._need, self._stride or self._need
        if stride < need:
            self._errcode = CONFIG
            return -1, CONFIG
        pin = Pinned(data)
        padding = stride - need
        at = self._skip
        if pin.nbytes < at:
            return 0, self._errcode
        self._skip = 0
        x, y, w, h = self._box
        left = h - self._row
        rows = min(left, (pin.nbytes - at + padding) // stride)
        if rows <= 0:
            return at, self._errcode
        im = self._im
        line = im.linesize
        first = y + (h - self._row - rows if self._up else self._row)
        to = im.overwrite() if rows == im.ysize and w == im.xsize and self._op < _BAND else im.wptr()
        check(lib.ti_unpack(
            self._op, pin.ptr + at, pin.nbytes - at, stride, to + first * line + x * im.pixelsize,
            (rows - 1) * line + w * im.pixelsize, line, w, rows, self._up))
        self._row += rows
        if rows == left:
            return -1, self._errcode
        at += rows * stride - padding
        if pin.nbytes - at < padding:
            self._skip = padding
            return at, self._errcode
        return at + padding, self._errcode


class RawEncoder:
    """Hands out whole packed rows, as many as fit each buffer."""

    pushes_fd = False

    def __init__(self, op: int, bits: int, rawmode: str, stride: int, ystep: int):
        self._op, self._bits, self._stride, self._up = op, bits, stride, ystep < 0
        self._im = None
        self._row = 0
        self._errcode = 0

    def setimage(self, im, extents=None) -> None:
        x0, y0, x1, y1 = tile_box(im, extents, SystemError)
        self._im, self._box = im, (x0, y0, x1 - x0, y1 - y0)
        self._need = (self._bits * (x1 - x0) + 7) // 8

    def setfd(self, fd) -> None:
        self._fd = fd

    def cleanup(self) -> None:
        pass

    def _fill(self, ptr, room: int, stride: int, rows: int) -> None:
        im = self._im
        x, y, w, h = self._box
        first = y + (h - self._row - rows if self._up else self._row)
        line = im.linesize
        check(lib.ti_pack(
            self._op, im.rptr + first * line + x * im.pixelsize, (rows - 1) * line + w * im.pixelsize, line,
            ptr, room, stride, w, rows, self._up))
        self._row += rows
        if self._row == h:
            self._errcode = END

    def _stride_or_fail(self, room: int) -> int:
        stride = self._stride if self._stride > 0 else self._need
        if stride < self._need or room < stride:
            self._errcode = CONFIG
            return 0
        return stride

    def encode(self, bufsize: int = 16384) -> tuple[int, int, bytes]:
        stride = self._stride_or_fail(bufsize)
        if not stride:
            return (-1 if 0 < self._stride < self._need else 0), self._errcode, b""
        rows = min(self._box[3] - self._row, bufsize // stride)
        data, ptr = raw_bytes(rows * stride)
        self._fill(ptr, rows * stride, stride, rows)
        return rows * stride, self._errcode, data

    def encode_to_file(self, fh: int, bufsize: int = 16384) -> int:
        # The caller can't see the pieces, so write everything in large ones.
        stride = self._stride_or_fail(bufsize)
        while stride and self._errcode == 0:
            rows = min(self._box[3] - self._row, max(1, (8 << 20) // stride))
            data, ptr = raw_bytes(rows * stride)
            self._fill(ptr, rows * stride, stride, rows)
            view = memoryview(data)
            while view:
                view = view[os.write(fh, view):]
        return self._errcode

    def encode_to_memory(self, fp, bufsize: int = 16384) -> int:
        """All of it into a `BytesIO`, which copies what it is given and shows nobody the pieces."""
        stride = self._stride_or_fail(bufsize)
        while stride and self._errcode == 0:
            rows = min(self._box[3] - self._row, max(1, (16 << 20) // stride))
            n = rows * stride
            block = Buffer(n)
            self._fill(block.unread(), n, stride, rows)
            fp.write((c_char * n).from_address(block.ptr))
        return self._errcode

    def encode_to_pyfd(self) -> tuple[int, int]:
        return 0, CONFIG


def raw_decoder(mode: str, rawmode: str, stride: int = 0, ystep: int = 1) -> RawDecoder:
    found = find_unpacker(mode, rawmode)
    if found is None:
        raise ValueError("unknown raw mode for given image mode")
    return RawDecoder(*found, rawmode, stride, ystep)


def _known(name: str, table) -> str:
    return name if name in table else ""


_RAW_NAMES = {r for t in (UNPACKERS, PACKERS) for modes in t.values() for r in modes}


def raw_encoder(mode: str, rawmode: str, stride: int = 0, ystep: int = 1) -> RawEncoder:
    found = find_packer(mode, rawmode)
    if found is None:
        raise ValueError(f"No packer found from {_known(mode, PACKERS)} to {_known(rawmode, _RAW_NAMES)}")
    return RawEncoder(*found, rawmode, stride, ystep)


def pack(im, rawmode: str) -> bytes | None:
    """The whole image as tightly packed `rawmode` bytes in one pass, or None if there's no packer."""
    found = find_packer(im.mode, rawmode)
    if found is None:
        return None
    op, bits = found
    w, h = im.size
    stride = (w * bits + 7) // 8
    data, ptr = raw_bytes(stride * h)
    if w and h:
        check(lib.ti_pack(op, im.buf.ptr, im.linesize * h, im.linesize, ptr, stride * h, stride, w, h, 0))
    return data


def unpack(mode: str, size: tuple[int, int], data, rawmode: str) -> ImagingCore | None:
    """A new image from tightly packed bytes. None when the plain path must run: an unknown pair, a
    raw mode that leaves some bands alone, or too little data."""
    found = find_unpacker(mode, rawmode)
    if found is None or found[0] >= _BAND:
        return None
    w, h = index(size[0]), index(size[1])
    stride = row_bytes(rawmode, found[1], w)
    if w <= 0 or h <= 0 or w > INT_MAX // 64:
        return None
    if type(data) is bytes:
        ptr, n = data, len(data)
    else:
        pin = Pinned(data)
        ptr, n = pin.ptr, pin.nbytes
    if n < stride * h:
        return None
    im = ImagingCore(mode, (w, h), zero=False)
    line = im.linesize
    check(lib.ti_unpack(found[0], ptr, n, stride, im.buf.ptr, line * h, line, w, h, 0))
    return im


def install(cls, module) -> None:
    module.raw_decoder, module.raw_encoder = raw_decoder, raw_encoder
    module.raw_pack, module.raw_unpack = pack, unpack
