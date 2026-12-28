"""zip_decoder, zip_encoder: PNG's compressed, filtered scanlines (`ZipDecode.c`, `ZipEncode.c`).

A PNG that is in order never gets here: `load` reads and decodes its chunks in one go. The decoder
object below takes data in pieces and reproduces what Pillow does with every kind of broken file.
"""
from __future__ import annotations

import ctypes
import io
import os
from operator import index
from ctypes import byref

from .buffers import Buffer
from .native import MALFORMED, OK, check, lib
from .raw import find_packer, find_unpacker, row_bytes, tile_box

_SMALL = 1 << 17  # pixels in bytes below which one engine call does everything
END, BROKEN, UNKNOWN = 1, -2, -3  # ImagingCodec error codes
WANT_INPUT, TOO_FAR = 0, 5  # see `inflate.blood`

# (mode, rawmode) -> kind, scale, bits a pixel, bytes a pixel; see `unpack.blood`
_FROM_FILE = {
    ("1", "1"): (3, 255, 1, 1),
    ("L", "L"): (0, 1, 8, 1), ("L", "L;2"): (3, 0x55, 2, 1), ("L", "L;4"): (3, 0x11, 4, 1),
    ("P", "P"): (0, 1, 8, 1), ("P", "L"): (0, 1, 8, 1),
    ("P", "P;1"): (3, 1, 1, 1), ("P", "P;2"): (3, 1, 2, 1), ("P", "P;4"): (3, 1, 4, 1),
    ("I;16", "I;16"): (0, 1, 16, 2), ("I;16", "I;16B"): (2, 1, 16, 2), ("I;16B", "I;16B"): (0, 1, 16, 2),
    ("LA", "LA"): (4, 1, 16, 4), ("PA", "PA"): (4, 1, 16, 4), ("PA", "LA"): (4, 1, 16, 4),
    ("RGBA", "LA"): (4, 1, 16, 4), ("RGBA", "LA;16B"): (7, 1, 32, 4),
    ("RGB", "RGB"): (1, 1, 24, 4), ("RGBX", "RGB"): (1, 1, 24, 4),
    ("RGB", "RGB;16B"): (5, 1, 48, 4), ("RGBX", "RGB;16B"): (5, 1, 48, 4),
    ("RGBA", "RGBA"): (0, 1, 32, 4), ("RGBA", "RGBA;16B"): (6, 1, 64, 4),
}
# (mode, rawmode) -> kind, bits a pixel; see `pack.blood`
_TO_FILE = {
    ("1", "1"): (4, 1), ("1", "L"): (0, 8),
    ("L", "L"): (0, 8), ("L", "L;1"): (4, 1), ("L", "L;2"): (5, 2), ("L", "L;4"): (6, 4),
    ("P", "P"): (0, 8), ("P", "P;1"): (4, 1), ("P", "P;2"): (5, 2), ("P", "P;4"): (6, 4),
    ("I;16", "I;16"): (0, 16), ("I;16", "I;16B"): (3, 16), ("I;16B", "I;16B"): (0, 16),
    ("LA", "LA"): (2, 16), ("PA", "PA"): (2, 16),
    ("RGB", "RGB"): (1, 24), ("RGBA", "RGB"): (1, 24), ("RGBX", "RGB"): (1, 24),
    ("RGB", "RGBA"): (0, 32), ("RGBA", "RGBA"): (0, 32),
}


class _Walk(ctypes.Structure):
    _fields_ = [("status", ctypes.c_int64), ("need", ctypes.c_uint64), ("chunks", ctypes.c_uint64),
                ("data", ctypes.c_uint64), ("end", ctypes.c_uint64), ("sequence", ctypes.c_int64)]


def _address(data) -> tuple[int, int]:
    """Where a bytes-like object's memory is. The caller keeps `data` alive."""
    if type(data) is bytes:
        return ctypes.cast(data, ctypes.c_void_p).value, len(data)
    n = memoryview(data).nbytes
    return (ctypes.addressof(ctypes.c_char.from_buffer(data)) if n else 0), n


class ZipDecoder:
    _raw = None
    pulls_fd = False

    def __init__(self, mode: str, rawmode: str, interlaced: int = 0):
        self._op = None
        self._format = _FROM_FILE.get((mode, rawmode))
        if self._format is None:
            # No PNG holds this, but `frombytes` may ask for it: undo the filters here, unpack in `raw`.
            found = find_unpacker(mode, rawmode)
            if found is None:
                raise ValueError("unknown raw mode for given image mode")
            self._op, self._bits = found
            self._rawmode = rawmode
        self._interlaced = 1 if interlaced else 0
        self._im = None
        self._raw = None  # filtered scanlines so far
        self._over = False

    def setimage(self, im, extents=None) -> None:
        x0, y0, x1, y1 = tile_box(im, extents)
        if self._im is not None:
            raise ValueError("decoder already has an image")
        self._im = im
        # Pillow forgets the offset of interlaced data.
        self._at = (0, 0) if self._interlaced else (x0, y0)
        w, h = x1 - x0, y1 - y0
        if self._op is None:
            self._shape = (*self._format, w, h, self._interlaced)
        elif self._bits >= 8:
            self._shape = (8, 1, self._bits, (self._bits + 7) // 8, w, h, self._interlaced)
        elif self._interlaced:
            self._shape = (3, 1, self._bits, 1, w, h, 1)
        else:  # rows of bytes are filtered the same way
            self._shape = (0, 1, 8, 1, row_bytes(self._rawmode, self._bits, w), h, 0)
        self._size_out = w, h

    def setfd(self, fd) -> None:
        self._fd = fd

    def decode(self, data) -> tuple[int, int]:
        n = len(data)
        if self._raw is None:
            self._size = lib.ti_png_stream_size(*self._shape)
            self._raw = Buffer(self._size + 16)
            self._state = Buffer(lib.ti_zlib_state_size(), zero=True)
            self._pos = self._rows_to = 0
            self._tail = b""
        if n == 0 or self._over:
            return n, 0
        # Pillow says it used up everything, and so do we; what the next call needs again is ours to keep.
        given = self._tail + bytes(data)
        ptr, size = _address(given)
        raw, state, before = self._raw, self._state, self._pos
        code, used, now = self._inflate(ptr, size - 1)
        if code == WANT_INPUT:
            # At the end of a row zlib has already read what the next one starts with. If that took the last
            # byte, Pillow leaves the loop, and rows that need no more input wait for the next call. So see
            # which row that is (every call may finish one), and take the last byte again then.
            waits = lib.ti_png_row_end(max(now, before + 1), *self._shape)
            keep = ctypes.string_at(state.ptr, state.nbytes)
            code, more, now = self._inflate(ptr + used, size - used)
            if waits < now or (code == TOO_FAR and waits == now != self._size):
                ctypes.memmove(state.ptr, keep, len(keep))
                code, now = WANT_INPUT, waits
            else:
                used += more
        self._pos = now
        # Most errors in the data lose the row that was just completed.
        to = max(before, now - 1) if code == -1 else now
        bad = lib.ti_png_unknown_filter(raw.ptr, raw.nbytes, before, to, *self._shape)
        self._rows_to = bad
        if bad < to:
            return self._finish(UNKNOWN)
        if code == -1:
            return self._finish(BROKEN)
        if now == self._size:
            return self._finish(0)
        if code == TOO_FAR:
            return self._finish(BROKEN)
        if code == 1:
            # The stream is too short. Pillow stops without an error if it ends right after a row.
            if now > before and lib.ti_png_row_end(now, *self._shape) == now:
                return self._finish(0)
            self._over = True
        elif code == 3:
            self._over = True
        self._tail = given[used:]
        return n, 0

    def _inflate(self, ptr: int, size: int) -> tuple[int, int, int]:
        """(code, bytes used, scanline bytes so far)"""
        used, pos = ctypes.c_uint64(), ctypes.c_uint64()
        code = lib.ti_zlib_resume(ptr, size, self._state.ptr, self._size, self._raw.ptr, self._size, byref(used), byref(pos))
        if code == 0:
            check(0)
        return code - 2, used.value, pos.value

    def _finish(self, errcode: int) -> tuple[int, int]:
        self._over = True
        self.cleanup()
        return -1, errcode

    def cleanup(self) -> None:
        """Writes the rows that are complete. Nobody can tell that they were not there before."""
        raw, self._raw = self._raw, None
        if raw is None or not self._rows_to:
            return
        ctypes.memset(raw.ptr + self._rows_to, 0, 16)
        if self._op is not None:
            return self._unpack(raw)
        _write(self._im, self._at, self._shape, lambda out, n: check(
            lib.ti_png_unfilter(raw.ptr, raw.nbytes, self._rows_to, *self._shape, out, n)), whole=False)

    def _unpack(self, raw: Buffer) -> None:
        im, (w, h), (x, y), px, across = self._im, self._size_out, self._at, *self._shape[3:5]
        row = across * px
        flat = Buffer(row * h, zero=True)
        check(lib.ti_png_unfilter(raw.ptr, raw.nbytes, self._rows_to, *self._shape, flat.ptr, flat.nbytes))
        if self._interlaced and self._bits < 8:  # a byte each: back to bits
            op, bits = find_packer("P", f"P;{self._bits}")
            row = (w * bits + 7) // 8
            bits_of = Buffer(row * h)
            check(lib.ti_pack(op, flat.ptr, flat.nbytes, w, bits_of.ptr, bits_of.nbytes, row, w, h, 0))
            flat = bits_of
        rows = h if self._interlaced else self._rows_to // (row_bytes(self._rawmode, self._bits, w) + 1)
        line, to = im.linesize, im.pixelsize
        out = im.wptr() + y * line + x * to
        if self._interlaced and self._rawmode.endswith(";L"):
            # Pillow unpacks these a pixel at a time, so there are no separate bands in a row.
            for i in range(h):
                check(lib.ti_unpack(self._op, flat.ptr + i * row, row, px, out + i * line, w * to, to, 1, w, 0))
        elif rows:
            check(lib.ti_unpack(self._op, flat.ptr, row * rows, row, out, (rows - 1) * line + w * to, line, w, rows, 0))

    __del__ = cleanup


def _write(im, at, shape, run, whole=True) -> int:
    """Runs `run(address, bytes)` on the pixels of a region of `im`, `shape` pixels at `at`."""
    px, w, h = shape[3:6]
    row = w * px
    if im.xsize == w and im.ysize == h:
        return run(im.overwrite() if whole else im.wptr(), im.nbytes)
    # Not all of the image: decode beside it.
    buf = Buffer(row * h)
    if not whole:
        for y in range(h):  # rows that never come keep what they had
            ctypes.memmove(buf.ptr + y * row, im.rptr + (at[1] + y) * im.linesize + at[0] * px, row)
    status = run(buf.ptr, buf.nbytes)
    if status == OK:
        check(lib.ti_png_place(buf.ptr, buf.nbytes, row, h, at[1] * im.linesize + at[0] * px, im.linesize,
                               im.wptr(), im.nbytes))
    return status


def load(im, fp, tile, first: int, sequence: int | None, interlaced: bool):
    """Decodes all of an image's data at once. `fp` stands anywhere, `tile` names the first chunk's
    data and `first` is its length. Answers `(where the data ends, last frame number)`, or None if
    anything at all is unusual; nothing has changed then but the position of `fp` and the pixels."""
    codec, extents, offset, rawmode = tile
    shape = _FROM_FILE.get((im.mode, rawmode))
    if codec != "zip" or shape is None or offset < 0:
        return None
    try:
        x0, y0, x1, y1 = tile_box(im, extents)
    except ValueError:
        return None
    shape = (*shape, x1 - x0, y1 - y0, 1 if interlaced else 0)
    at = (0, 0) if interlaced else (x0, y0)
    if im.nbytes <= _SMALL and at == (0, 0) and im.xsize == x1 and im.ysize == y1 and type(fp) is io.BytesIO:
        whole = fp.getvalue()
        if first < 1 << 32 and offset < len(whole) < 1 << 40:
            got = lib.ti_png_load(whole, len(whole), offset, first, -1 if sequence is None else sequence, *shape,
                                  im.overwrite(), im.nbytes)
            if got > 0:
                frames = got >> 40
                return offset + (got & (1 << 40) - 1) - 1, sequence if not frames else frames + (
                    -1 if sequence is None else sequence)
            check(got if got == 0 else OK)
    walk = _Walk()
    seq = -1 if sequence is None else sequence
    if type(fp) is io.BytesIO:
        # `getbuffer` would copy it all when someone else has the same bytes.
        whole = fp.getvalue()
        ptr, size = _address(whole)
        if offset >= size:
            return None
        ptr, size = ptr + offset, size - offset
        lib.ti_png_walk(ptr, size, first, seq, 1, byref(walk))
        if walk.status != 1 or not _decode(im, at, shape, ptr, size, first, walk):
            return None
    else:
        fp.seek(offset)
        got = _read(fp, first, seq, walk)
        if got is None or not _decode(im, at, shape, got.ptr, walk.need, first, walk):
            return None
    return offset + walk.end, None if walk.sequence < 0 else walk.sequence


def _read(fp, first: int, seq: int, walk: _Walk) -> Buffer | None:
    """Reads until every chunk with image data is there. Leaves the bytes read in `walk.need`."""
    try:
        left = os.fstat(fp.fileno()).st_size - fp.tell()
        into = fp.readinto
    except (AttributeError, OSError, ValueError):
        left, into = None, None
    have, want = 0, first + 12
    buf = None
    while True:
        if left is not None:
            want = min(want, left)
        if first > want:
            return None
        if buf is None or want > buf.nbytes:
            new = Buffer(want)
            if have:
                ctypes.memmove(new.ptr, buf.ptr, have)
            buf = new
        done = False
        while have < want:
            if into is not None:
                n = into((ctypes.c_char * (want - have)).from_address(buf.ptr + have))
            else:
                data = fp.read(want - have)
                n = len(data)
                if n > want - have:
                    return None
                ctypes.memmove(buf.ptr + have, bytes(data), n)
            if not n:
                done = True
                break
            have += n
        done = done or have == left
        lib.ti_png_walk(buf.ptr, have, first, seq, done, byref(walk))
        if walk.status == 1:
            walk.need = have
            return buf
        if walk.status < 0 or done:
            return None
        # Frames of an animation follow each other, so read ahead no more than what we already have.
        want = max(walk.need, have * 2)


def _decode(im, at, shape, ptr: int, size: int, first: int, walk: _Walk) -> bool:
    n = walk.data
    # The engine reads a big stream in parallel if some bytes follow it.
    if walk.chunks > 1 or (size < n + 32 and n > 50_000):
        whole = Buffer(n + 32)
        if lib.ti_png_join(ptr, size, first, walk.chunks, whole.ptr, n) != OK:
            return False
        ptr, size = whole.ptr, n + 32
    size_out = lib.ti_png_stream_size(*shape)
    more = lib.ti_zlib_scratch(n, size_out) if size >= n + 32 else 0
    raw = Buffer(size_out + 16 if more else lib.ti_png_raw_size(*shape))
    scratch = Buffer(more)
    status = _write(im, at, shape, lambda out, m: lib.ti_png_decode(
        ptr, size, n, *shape, scratch.ptr, more, raw.ptr, raw.nbytes, out, m))
    if status != MALFORMED:
        check(status)
    return status == OK


class ZipEncoder:
    pushes_fd = False

    def __init__(self, mode: str, rawmode: str, optimize: int = 0, compress_level: int = -1,
                 compress_type: int = -1, dictionary: bytes = b""):
        self._op = None
        if (mode, rawmode) in _TO_FILE:
            self._kind, self._bits = _TO_FILE[mode, rawmode]
        else:
            found = find_packer(mode, rawmode)
            if found is None:
                raise ValueError(f"No packer found from {mode} to {rawmode}")
            self._kind = 0
            self._op, self._bits = found
        self._plain = rawmode in ("P", "PA")
        self._level = 9 if optimize else 6 if compress_level == -1 else compress_level
        # Z_FILTERED for filtered rows, as in Pillow
        self._strategy = (0 if self._plain else 1) if compress_type == -1 else compress_type
        self._dictionary = bytes(dictionary)
        self._im = self._out = None

    def setimage(self, im, extents=None) -> None:
        self._im, self._box = im, tile_box(im, extents, SystemError)
        self._out = None

    def setfd(self, fd) -> None:
        self._fd = fd

    def valid(self) -> bool:
        return 0 <= self._level <= 9 and 0 <= self._strategy <= 4

    def compress(self, prefix: bytes = b"") -> memoryview:
        """The whole stream; with `prefix`, wrapped as one PNG chunk whose name (and first data) it is."""
        im, (x0, y0, x1, y1) = self._im, self._box
        w, h = x1 - x0, y1 - y0
        row = (w * self._bits + 7) // 8
        size = (row + 1) * h
        ptr, nbytes, px, line = im.rptr, im.nbytes, im.pixelsize, im.linesize
        kind, first = self._kind, y0 * line + x0 * px
        if self._op is not None:  # pack all of it, then it needs no more than filters
            flat = Buffer(row * h)
            check(lib.ti_pack(self._op, ptr + first, (h - 1) * line + w * px, line, flat.ptr, flat.nbytes, row, w, h, 0))
            px, kind, first = max(1, self._bits // 8), 0, 0
            ptr, nbytes, line, w = flat.ptr, flat.nbytes, row, row // px
        # zlib never looks further back than its window.
        words = self._dictionary[-32768:]
        scratch = Buffer(size + len(words))
        if words:
            ctypes.memmove(scratch.ptr, words, len(words))
        out = Buffer(lib.ti_zlib_bound(size))
        n = lib.ti_png_encode(ptr, nbytes, kind, px, line, first, w, h, self._plain, len(words), self._level,
                              self._strategy, prefix, len(prefix), scratch.ptr, scratch.nbytes, out.ptr, out.nbytes)
        check(min(n, 1))
        self._out, self._pos = out, 0
        block = (ctypes.c_char * n).from_address(out.ptr)
        block.owner = out  # the view keeps `block` alive, and that the memory
        self._bytes = memoryview(block).cast("B")
        return self._bytes

    def encode(self, bufsize: int = 16384) -> tuple[int, int, bytes]:
        if self._out is None:
            if not self.valid():
                return -1, -8, b""
            self.compress()
        data = bytes(self._bytes[self._pos:self._pos + bufsize])
        self._pos += len(data)
        return len(data), END if self._pos == len(self._bytes) else 0, data

    def encode_to_file(self, fh: int, bufsize: int = 16384) -> int:
        if not self.valid():
            return -8
        left = self.compress()
        while left:
            left = left[os.write(fh, left):]
        return END

    def encode_to_pyfd(self) -> tuple[int, int]:
        return 0, -8

    def cleanup(self) -> None:
        self._im = self._out = self._bytes = None


def save(im, mode: str, rawmode: str, config: tuple, prefix: bytes) -> memoryview | None:
    """An image's data as one whole PNG chunk, or None if it takes the long way round."""
    encoder = ZipEncoder(mode, rawmode, *config)
    encoder.setimage(im)
    # A chunk's length has 31 bits.
    if not encoder.valid() or im.nbytes >= 1 << 30:
        return None
    return encoder.compress(prefix)


def differing(a, b) -> tuple[int, int, int, int] | None:
    """The box around the pixels that differ between two images of the same mode and size."""
    if a.buf is b.buf or not a.nbytes:
        return None
    box = [ctypes.c_uint64() for _ in range(4)]
    status = check(lib.ti_png_differing(a.rptr, a.nbytes, b.rptr, b.nbytes, a.linesize, a.pixelsize, *map(byref, box)))
    return None if status == 2 else tuple(v.value for v in box)


def _blank(mode: str, size: tuple[int, int]):
    """An image with undefined pixels, for `load` to fill or its caller to `clear`."""
    from .image import ImagingCore

    return ImagingCore(mode, size, zero=False)


def _clear(im) -> None:
    ctypes.memset(im.wptr(), 0, im.nbytes)


_STATUS = {-1: "buffer overrun", -2: "broken data stream", -3: "unrecognized data stream contents",
           -8: "codec configuration error", -9: "out of memory"}


def install(cls, module) -> None:
    module.getcodecstatus = lambda status: _STATUS.get(index(status))
    cls.clear = _clear
    module.zip_blank = _blank
    module.zip_decoder = ZipDecoder
    module.zip_encoder = ZipEncoder
    module.zip_load = load
    module.zip_save = save
    module.zip_differing = differing
