"""The WebP container: which chunks a file holds, checked the way libwebp's `webp_dec.c` and
`demux.c` check them. Which damaged files open, and which don't, is decided here."""
from __future__ import annotations

from collections import namedtuple
from struct import unpack_from

ANIMATION, XMP, EXIF, ALPHA, ICCP = 2, 4, 8, 16, 32
_ALL_FLAGS = ANIMATION | XMP | EXIF | ALPHA | ICCP
_MOST_PAYLOAD = 2**32 - 1 - 8 - 1
_MOST_AREA = 2**32

# `image` is where the bitstream starts, `alph` the ALPH payload's range, or None
Headers = namedtuple("Headers", "width height alpha animated lossless image alph")
Frame = namedtuple("Frame", "x y width height alpha duration clear blend start end")


class Short(Exception):
    """The data ends before the file does."""


class Broken(Exception):
    """No amount of further data would make this a WebP file."""


def _u24(b, at: int) -> int:
    return b[at] | b[at + 1] << 8 | b[at + 2] << 16


def _u32(b, at: int) -> int:
    return unpack_from("<I", b, at)[0]


def _vp8_info(b, at: int, chunk_size: int) -> tuple[int, int]:
    """Size of a lossy bitstream, from its first ten bytes."""
    bits = _u24(b, at)
    w, h = (b[at + 7] << 8 | b[at + 6]) & 0x3FFF, (b[at + 9] << 8 | b[at + 8]) & 0x3FFF
    if (
        bytes(b[at + 3:at + 6]) != b"\x9d\x01\x2a" or bits & 1 or bits >> 1 & 7 > 3 or not bits >> 4 & 1
        or bits >> 5 >= chunk_size or not w or not h
    ):
        raise Broken
    return w, h


def _is_lossless(b, at: int, end: int) -> bool:
    return end - at >= 5 and b[at] == 0x2F and b[at + 4] >> 5 == 0


def _vp8l_info(b, at: int, end: int) -> tuple[int, int, bool]:
    if not _is_lossless(b, at, end):
        raise Broken
    bits = _u32(b, at + 1)
    return (bits & 0x3FFF) + 1, (bits >> 14 & 0x3FFF) + 1, bool(bits >> 28 & 1)


def headers(b, at: int, end: int, whole: bool) -> Headers:
    """`ParseHeadersInternal`. With `whole`, every chunk must be all there; without, only as much as
    says what the picture is."""
    if end - at < 12:
        raise Short
    riff, vp8x, flags, size = 0, False, 0, (0, 0)
    if b[at:at + 4] == b"RIFF":
        riff = _u32(b, at + 4)
        if b[at + 8:at + 12] != b"WEBP" or riff < 12 or riff > _MOST_PAYLOAD:
            raise Broken
        if whole and riff > end - at - 8:
            raise Short
        at += 12
    if end - at < 8:
        raise Short
    if b[at:at + 4] == b"VP8X":
        if _u32(b, at + 4) != 10:
            raise Broken
        if end - at < 18:
            raise Short
        flags, size, vp8x = _u32(b, at + 8), (1 + _u24(b, at + 12), 1 + _u24(b, at + 15)), True
        if size[0] * size[1] >= _MOST_AREA or not riff:
            raise Broken
        at += 18
    alpha, animated = bool(flags & ALPHA), bool(flags & ANIMATION)
    if animated and not whole:
        return Headers(*size, alpha, True, False, at, None)
    alph = None
    try:
        if vp8x or (not riff and b[at:at + 4] == b"ALPH"):
            at, alph = _skip_optional(b, at, end, riff)
        if end - at < 8:
            raise Short
        tag = b[at:at + 4]
        if tag == b"VP8 " or tag == b"VP8L":
            lossless, n = tag == b"VP8L", _u32(b, at + 4)
            if riff >= 12 and n > riff - 12:
                raise Broken
            if whole and n > end - at - 8:
                raise Short
            at += 8
        else:
            lossless, n = _is_lossless(b, at, end), end - at
        if n > _MOST_PAYLOAD:
            raise Broken
        if end - at < (5 if lossless else 10):
            raise Short
        if lossless:
            w, h, alpha = _vp8l_info(b, at, end)
        else:
            w, h = _vp8_info(b, at, n)
        if vp8x and size != (w, h):
            raise Broken
    except Short:
        if not vp8x or whole:
            raise
        w, h, lossless = *size, False
    return Headers(w, h, alpha or alph is not None, animated, lossless, at, alph)


def _skip_optional(b, at: int, end: int, riff: int):
    """Finds the image chunk among metadata, remembering the alpha seen on the way."""
    total, alph = 22, None
    while True:
        if end - at < 8:
            raise Short
        n = _u32(b, at + 4)
        if n > _MOST_PAYLOAD:
            raise Broken
        disk = (8 + n + 1) & ~1
        total += disk
        if riff and total > riff:
            raise Broken
        tag = b[at:at + 4]
        if tag == b"VP8 " or tag == b"VP8L":
            return at, alph
        if end - at < disk:
            raise Short
        if tag == b"ALPH":
            alph = at + 8, at + 8 + n
        at += disk


class Demux:
    """A complete file taken apart. Raises `Broken` or `Short` for anything libwebp's demuxer refuses."""

    def __init__(self, b: bytes):
        self.b, self.end, self.riff = b, len(b), 0
        self.flags, self.loop, self.background = 0, 1, 0xFFFFFFFF
        self.frames: list[Frame] = []
        self.chunks: list[tuple[bytes, int, int]] = []
        if len(b) < 20:
            raise Short
        self.riff = _u32(b, 4)
        if b[:4] != b"RIFF" or b[8:12] != b"WEBP" or not 8 <= self.riff <= _MOST_PAYLOAD:
            return self._bare()
        self.riff += 8
        if len(b) < self.riff:
            raise Short
        self.end = self.riff
        tag = b[12:16]
        if tag == b"VP8X":
            self._extended()
        elif tag == b"VP8 " or tag == b"VP8L":
            at = self._image(12)
            if at != self.end and self.end - at < 8:
                raise Short
            f = self.frames[0]
            self.size = f.width, f.height
            self.flags = ALPHA if f.alpha else 0
        else:
            raise Broken

    def _bare(self) -> None:
        """A bitstream with no file around it."""
        info = headers(self.b, 0, self.end, False)
        self.size = info.width, info.height
        self.flags = ALPHA if info.alpha else 0
        self.frames.append(Frame(0, 0, *self.size, info.alpha, 0, False, True, 0, self.end))

    def _room(self, at: int, n: int) -> None:
        if at + n > self.end:
            raise Broken

    def _extended(self) -> None:
        b, at = self.b, 20
        n = _u32(b, 16)
        if not 10 <= n <= _MOST_PAYLOAD:
            raise Broken
        n += n & 1
        self._room(at, n + 8)
        self.flags = b[20]
        self.size = w, h = 1 + _u24(b, 24), 1 + _u24(b, 27)
        if w * h >= _MOST_AREA:
            raise Broken
        at += n
        self._list(at)
        if not self.frames or self.flags & ~_ALL_FLAGS:
            raise Broken
        animated = bool(self.flags & ANIMATION)
        for f in self.frames:
            if (f.x + f.width > w or f.y + f.height > h) if animated else (f.x, f.y, f.width, f.height) != (0, 0, w, h):
                raise Broken

    def _list(self, at: int) -> None:
        b, animated, seen_anim = self.b, self.flags & ANIMATION, False
        keep = {b"ICCP": self.flags & ICCP, b"EXIF": self.flags & EXIF, b"XMP ": self.flags & XMP}
        while True:
            tag, n = b[at:at + 4], _u32(b, at + 4)
            if n > _MOST_PAYLOAD:
                raise Broken
            padded = n + (n & 1)
            self._room(at + 8, padded)
            if tag == b"VP8X":
                raise Broken
            if tag in (b"ALPH", b"VP8 ", b"VP8L"):
                if seen_anim or animated or self.frames:
                    raise Broken
                at = self._image(at)
            elif tag == b"ANIM" and not seen_anim:
                if padded < 6:
                    raise Broken
                seen_anim = True
                self.background, self.loop = unpack_from("<IH", b, at + 8)
                at += 8 + padded
            elif tag == b"ANMF":
                if not seen_anim or padded < 16:
                    raise Broken
                at = self._frame(at + 8, padded - 16)
            else:
                if tag != b"ANIM" and keep.get(tag, True):
                    self.chunks.append((tag, at + 8, at + 8 + n))
                at += 8 + padded
            if at == self.end:
                return
            if self.end - at < 8:
                raise Short

    def _frame(self, at: int, n: int) -> int:
        b = self.b
        if (1 + _u24(b, at + 6)) * (1 + _u24(b, at + 9)) >= _MOST_AREA:
            raise Broken
        bits = b[at + 15]
        place = 2 * _u24(b, at), 2 * _u24(b, at + 3), _u24(b, at + 12), bool(bits & 1), not bits & 2
        start = at + 16
        at = self._image(start, n, place)
        if at - start > n:
            raise Broken
        return at

    def _image(self, at: int, least: int = 0, place=None) -> int:
        """`StoreFrame`: at most one ALPH and one picture chunk. Returns where it stopped."""
        b, alph, image, info = self.b, None, None, None
        if self.end - at < max(8, least):
            raise Short
        while True:
            tag, n = b[at:at + 4], _u32(b, at + 4)
            if n > _MOST_PAYLOAD:
                raise Broken
            stop = at + 8 + n + (n & 1)
            self._room(stop, 0)
            if tag == b"ALPH" and alph is None:
                alph = at, stop
            elif (tag == b"VP8 " or tag == b"VP8L") and not (tag == b"VP8L" and alph):
                if image:
                    break
                info = headers(b, at, stop, False)
                image = at, stop
            elif tag == b"VP8L":
                raise Broken
            else:
                break
            at = stop
            if at == self.end:
                break
            if self.end - at < 8:
                raise Short
        single = place is None
        alpha = image is not None and info.alpha or alph is not None
        if single and alph and not self.flags & ALPHA:
            alph, alpha = None, False
        if image is None:
            if single or (alph and self.flags & ANIMATION):
                raise Broken
            return at  # nothing in here for this reader: the caller goes on with what comes next
        if alph and alph[0] > image[0]:
            raise Broken
        if single or self.flags & ANIMATION:
            x, y, *how = place or (0, 0, 0, False, True)
            self.frames.append(Frame(x, y, info.width, info.height, alpha, *how, alph[0] if alph else image[0], image[1]))
        return at

    def chunk(self, name: bytes):
        for tag, start, stop in self.chunks:
            if tag == name:
                return self.b[start:stop]
        return None
