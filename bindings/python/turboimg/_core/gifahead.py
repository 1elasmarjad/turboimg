"""Frames of a GIF animation, decoded a few at a time. Pillow decodes one when it is asked for; whoever
asks for the second usually goes on to the rest."""
from __future__ import annotations

import ctypes
import io

from .buffers import Buffer
from .image import ImagingCore
from .native import check, lib

_WORDS = 6  # per frame, see `turboimg.gif.find_frames`
_FIRST, _MOST = 4, 24  # frames in the first batch, and in the largest
_HELD = 1 << 23  # pixels a batch may have
_READ = 1 << 20  # what a file is asked for at first
_PAD = 4200  # `turboimg.gif.PAD`


class Early:
    """Decoded frames nobody has asked for yet, by where their data starts in the file."""

    def __init__(self):
        self._ready = {}
        self._count, self._read = _FIRST, _READ

    def take(self, fp, tile, alone):
        """The pixels of `tile`, a buffer of `width * height` bytes. None when something about it is odd:
        what Pillow then makes of the frame depends on the pieces it reads. With `alone` no other frame is
        decoded with it."""
        _, (x0, y0, x1, y1), start, (bits, interlace, transparency) = tile
        kind = (x1 - x0, y1 - y0, bits, int(bool(interlace)))
        if start not in self._ready:
            self._ready.clear()
            self._decode(fp, start, kind, 1 if alone else self._count)
            if not alone:
                self._count = min(self._count * 4, _MOST)
        found = self._ready.pop(start, None)
        return found[1] if found and found[0] == kind else None

    def _decode(self, fp, start, kind, most) -> None:
        w, h, bits, _ = kind
        if not 0 < w * h or bits > 12:
            return
        words, count = (ctypes.c_uint64 * (most * _WORDS))(), (ctypes.c_uint64 * 1)()
        if type(fp) is io.BytesIO:
            data, at = fp.getvalue(), start
            if at < len(data):
                check(lib.ti_gif_find(data, len(data), at, words, len(words), count, 1))
        else:
            fp.seek(start)
            data, at = b"", 0
            while not count[0]:
                more = fp.read(self._read)
                if not more or not isinstance(more, bytes):
                    return
                data += more
                check(lib.ti_gif_find(data, len(data), at, words, len(words), count, 1))
                if count[0] < most:
                    self._read = min(self._read * 4, 1 << 26)
        if not count[0]:
            return
        words[2:6] = kind
        most, n = w * h, 0
        for i in range(count[0]):
            wide, high = words[i * _WORDS + 2:i * _WORDS + 4]
            size = max(most, wide * high)
            if i and (not wide * high or size * (i + 1) > _HELD):
                break
            most, n = size, i + 1
        slot = most + 1
        out = Buffer(n * slot)
        room = Buffer(slot + _PAD if n == 1 else 1)
        check(lib.ti_gif_decode_ahead(
            data, len(data), words, n * _WORDS, slot, room.ptr, room.nbytes, out.ptr, n * slot))
        for i in range(n):
            if ctypes.c_ubyte.from_address(out.ptr + i * slot + most).value:
                f = words[i * _WORDS:(i + 1) * _WORDS]
                pixels = out.part(i * slot, f[2] * f[3])
                pixels.shares = 1  # nobody else sees them, so writing in place is fine
                self._ready[f[0] - at + start] = tuple(f[2:]), pixels


def put(im, tile, pixels) -> bool:
    """Lays a frame's pixels into an image of one byte a pixel."""
    _, box, _, (_, _, transparency) = tile
    if transparency >= 0 or im.mode not in ("L", "P") or box[2] > im.xsize or box[3] > im.ysize:
        return False
    if box == (0, 0, im.xsize, im.ysize):
        im.take(pixels)
        return True
    part = ImagingCore("L", (box[2] - box[0], box[3] - box[1]), zero=False)
    part.take(pixels)
    im.paste(part, box)
    return True
