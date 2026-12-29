"""WebPAnimEncoder: libwebp's `anim_encode.c`. Each frame is stored as the part that changed, cut from a
canvas that is left alone or cleared first, and now and then as a key frame. The choices between these
compare file sizes, so they can differ from libwebp's where our sizes do."""
from __future__ import annotations

import math
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from ctypes import c_uint64
from operator import index
from struct import pack

from .buffers import Buffer
from .native import check, lib
from .pointers import Pinned
from .webpfile import Demux
from .webpread import decode_frame
from .webpwrite import (
    BAD_DIMENSION, WIDEST, Failure, Frame, assemble, config, disk_size, encode, image_of, pixels, text,
)

_NEVER = 2**31 - 1
_NO_DELTA = 1 << 32
_MAX_DURATION = 1 << 24
_CACHED = 30
# Pictures up to this many pixels leave cores idle, so several are coded at a time. None of them can be too
# big for the format, which has to be known at once.
_SMALL, _AT_ONCE = 1 << 20, 6
_FEW_COLORS, _MANY_COLORS = 31, 194
_BLANK_LOSSLESS = [(b"VP8L", bytes.fromhex("2f00000010888808"))]
_BLANK_LOSSY = [
    (b"ALPH", b"\0\0"), (b"VP8 ", bytes.fromhex("3001009d012a0100010002003425a400037000fefbfd5000")),
]


def _slack(quality: float) -> int:
    val = math.pow(quality / 100.0, 0.5)
    return int(31 * (1 - val) + val + 0.5) * 255


class _Slot:
    """A frame in waiting, as a change to the one before and, if tried, on its own."""

    __slots__ = ("sub", "key", "is_key")

    def __init__(self):
        self.sub = self.key = None
        self.is_key = False


class WebPAnimEncoder:
    def __init__(self, size, background, loop, minimize_size, kmin, kmax, allow_mixed, verbose):
        w, h = size
        if w <= 0 or h <= 0:
            raise ValueError("invalid canvas dimensions")
        if w * h >= 2**32:
            raise RuntimeError("could not create encoder object")
        self._size, self._bytes = (w, h), w * h * 4
        self._loop, self._background = loop, background
        self._minimize, self._mixed = bool(minimize_size), bool(allow_mixed)
        self._kmin, self._kmax = self._key_range(kmin, kmax, self._minimize)
        self._prev = None  # the canvas before this frame; None is a blank one
        self._waiting: list[_Slot] = []
        self._done: list[Frame] = []
        self._flush = 0
        self._best, self._keyframe = _NO_DELTA, -1
        self._since_key = 0
        self._first_time = self._last_time = 0
        self._undecided, self._first, self._null = False, True, False
        self._seen = 0
        self._rect = (0, 0, 0, 0)
        self._last_how = None
        self._pool, self._busy = None, deque()

    @staticmethod
    def _key_range(kmin: int, kmax: int, never: bool) -> tuple[int, int]:
        if never:
            kmin, kmax = _NEVER - 1, _NEVER
        if kmax == 1:
            return 0, 0
        if kmax <= 0:
            kmin, kmax = _NEVER - 1, _NEVER
        if kmin >= kmax:
            kmin = kmax - 1
        elif kmin < kmax // 2 + 1 < kmax:
            kmin = kmax // 2 + 1
        return max(kmin, kmax - _CACHED), kmax

    # -- frames in ------------------------------------------------------------
    def add(self, capsule, timestamp, lossless, quality, alpha_quality, method) -> None:
        if capsule is None:
            if self._first or self._lengthen(timestamp) is None:
                self._null, self._last_time = True, timestamp
                if self._first:
                    self._first_time = timestamp
            return
        s = image_of(capsule)
        how = config(lossless, quality, alpha_quality, method)
        ptr, alpha = pixels(s)
        if self._first:
            self._first_time = timestamp
        elif problem := self._lengthen(timestamp):
            raise RuntimeError(problem)
        w, h = self._size
        if (s.xsize, s.ysize) != (w, h):
            raise RuntimeError("ERROR adding frame: Invalid frame dimensions.")
        try:
            if w > WIDEST or h > WIDEST:
                raise Failure(BAD_DIMENSION)
            now = Buffer(self._bytes)
            check(lib.ti_webp_canvas(ptr, self._bytes, w, h, alpha, now.unread(), self._bytes))
            self._cache(now, how)
        except Failure as e:
            raise RuntimeError(f"ERROR adding frame. WebPEncodingError: {e.args[0]}.") from None
        self._flush_frames()
        self._last_time = timestamp

    def _lengthen(self, timestamp: int) -> str | None:
        """Shows the last frame until `timestamp`. Returns what is wrong with that, if anything."""
        duration = (timestamp - self._last_time) & 0xFFFFFFFF
        if duration >= _MAX_DURATION:
            return "ERROR adding frame: timestamps must be non-decreasing."
        self._extend(duration)
        return None

    def _extend(self, duration: int) -> None:
        last = self._waiting[-1]
        total = last.sub.duration + duration
        if total < _MAX_DURATION:
            last.sub.duration = total
            if last.key:
                last.key.duration = total
            return
        # Longer than the format can say: an invisible frame takes the rest.
        slot = _Slot()
        blank = _BLANK_LOSSLESS if self._last_how[0] or self._mixed else _BLANK_LOSSY
        slot.sub = Frame(0, 0, 1, 1, blank, blend=True)
        slot.sub.duration = duration
        self._waiting.append(slot)
        self._since_key += 1
        self._flush, self._undecided, self._rect = len(self._waiting) - 1, False, (0, 0, 1, 1)

    def _cache(self, now: Buffer, how: tuple) -> None:
        """`CacheFrame`: codes the frame, twice when it may become a key frame."""
        slot = _Slot()
        self._waiting.append(slot)
        self._last_how = how
        count = len(self._waiting)
        try:
            if self._first:
                slot.key = slot.sub = self._code(now, how, True)
                slot.is_key = True
                self._flush = self._since_key = 0
                self._undecided = False
            else:
                self._since_key += 1
                slot.sub = self._code(now, how, False)
                if slot.sub is None:  # nothing changed
                    self._waiting.pop()
                    self._since_key -= 1
                    self._seen += 1
                    return
                if self._since_key <= self._kmin:
                    self._flush, self._undecided = count - 1, False
                else:
                    self._consider_key(slot, now, how, count)
        except Failure:
            self._waiting.pop()
            if not self._first:
                self._since_key -= 1
            raise
        self._prev, self._first = now, False
        self._seen += 1

    def _consider_key(self, slot: _Slot, now: Buffer, how: tuple, count: int) -> None:
        sub_rect = self._rect
        slot.key = self._code(now, how, True)
        delta = slot.key.size - slot.sub.size
        if delta <= self._best:
            if self._keyframe >= 0:
                self._waiting[self._keyframe].is_key = False
            slot.is_key = self._undecided = True
            self._keyframe, self._best, self._flush = count - 1, delta, count - 1
        else:
            self._undecided = False
        if self._since_key >= self._kmax:
            self._flush, self._since_key = count - 1, 0
            self._keyframe, self._best = -1, _NO_DELTA
        if not self._undecided and not slot.is_key:
            self._rect = sub_rect

    # -- one frame ------------------------------------------------------------
    def _changed(self, prev, now, key: bool, may_be_empty: bool, slack: int, rect) -> tuple:
        if not key or self._first:
            r = (c_uint64 * 4)(*rect)
            check(lib.ti_webp_changed(prev.ptr, self._bytes, now.ptr, self._bytes, *self._size, slack, r, 4))
            rect = tuple(r)
        x, y, w, h = rect
        if not w or not h:
            if may_be_empty:
                return rect
            w = h = 1
        return x & ~1, y & ~1, w + (x & 1), h + (y & 1)

    def _rects(self, prev, now, key: bool, may_be_empty: bool, quality: float) -> tuple:
        """Where to cut a lossless frame and where a lossy one."""
        exact = self._changed(prev, now, key, may_be_empty, 0, (0, 0, *self._size))
        if may_be_empty and not exact[2]:
            return exact, exact
        return exact, self._changed(prev, now, key, may_be_empty, _slack(quality), exact)

    def _code(self, now: Buffer, how: tuple, key: bool) -> Frame | None:
        """`SetFrame`: the smallest of the ways to store this frame, or None if it shows nothing new."""
        prev = self._prev
        if prev is None:
            prev = Buffer(self._bytes, zero=True)
        lossless, quality = how[0], how[1]
        rects = self._rects(prev, now, key, not self._first, quality)
        if ((lossless or self._mixed) and not rects[0][2]) or ((not lossless or self._mixed) and not rects[1][2]):
            return None
        tries = [(False, prev, rects)]
        if not key and not self._undecided:
            cleared = Buffer(self._bytes)
            r = self._rect
            check(lib.ti_webp_compose(
                prev.ptr, self._bytes, *r, 1, None, 0, 0, 0, 0, 0, 0, *self._size, cleared.unread(), self._bytes))
            other = self._rects(cleared, now, key, False, quality)
            pick = 0 if lossless else 1
            if self._minimize:
                tries.append((True, cleared, other))
            elif other[pick][2] * other[pick][3] < rects[pick][2] * rects[pick][3]:
                tries = [(True, cleared, other)]
        ways = [c for clear, base, two in tries for c in self._candidates(clear, base, now, two, how, key)]
        _, clear, frame = ways[0] if len(ways) == 1 else min(ways, key=lambda c: (c[2].size, c[0]))
        if not key:
            self._clear_before(clear)
        self._rect = frame.x, frame.y, frame.width, frame.height
        return frame

    def _candidates(self, clear: bool, base, now, rects, how, key):
        """Yields (rank, clear, frame). Ranks break ties between sizes as libwebp does."""
        lossless = bool(how[0])
        kinds = [lossless]
        if self._mixed:
            kinds = [True, False]
            if not self._minimize:
                count = (c_uint64 * 1)()
                check(lib.ti_webp_colors(now.ptr, self._bytes, *self._size, *rects[0], count, 1))
                kinds = [True] * (count[0] < _MANY_COLORS) + [False] * (count[0] >= _FEW_COLORS)
        for ll in kinds:
            x, y, w, h = rect = rects[0 if ll else 1]
            cut = Buffer(w * h * 4)
            blend = check(lib.ti_webp_cut(
                None if key else base.ptr, 0 if key else self._bytes, now.ptr, self._bytes, *self._size, *rect,
                0 if ll else _slack(how[1]), cut.unread(), w * h * 4)) == 2
            chunks = self._encode(cut, w, h, (int(ll), *how[1:]), 0 if blend and not ll else 60)
            yield (0 if ll else 2) + clear, clear, Frame(x, y, w, h, chunks, blend)

    def _encode(self, cut: Buffer, w: int, h: int, how: tuple, smooth: int):
        """The chunks for `cut`, or a promise of them."""
        if w * h > _SMALL:
            return encode(cut.ptr, w, h, 1, how, smooth)
        if self._pool is None:
            self._pool = ThreadPoolExecutor(_AT_ONCE)
        elif len(self._busy) >= 2 * _AT_ONCE:
            self._busy.popleft().result()
        job = self._pool.submit(lambda: encode(cut.ptr, w, h, 1, how, smooth))
        self._busy.append(job)
        return job

    def _clear_before(self, clear: bool) -> None:
        """How the frame before this one leaves the canvas."""
        before = self._waiting[-2]
        if self._undecided:
            before.sub.clear = before.key.clear = clear
        else:
            (before.key if before.is_key else before.sub).clear = clear

    def _flush_frames(self) -> None:
        n = self._flush
        for slot in self._waiting[:n]:
            self._done.append(slot.key if slot.is_key else slot.sub)
        del self._waiting[:n]
        self._flush = 0
        if self._keyframe >= 0:
            self._keyframe -= n

    # -- the file -------------------------------------------------------------
    def assemble(self, icc, exif, xmp) -> bytes:
        icc, exif, xmp = text(icc, 1), text(exif, 2), text(xmp, 3)
        if not self._seen:
            raise RuntimeError("ERROR: No frames to assemble.")
        if not self._null and self._seen > 1 and self._waiting:
            self._extend(int(((self._last_time & 0xFFFFFFFF) - self._first_time) / (self._seen - 1)))
        self._flush = len(self._waiting)
        self._flush_frames()
        if not 0 <= self._loop < 65536:
            raise RuntimeError("ERROR assembling WebP: -1.")
        frames, chunks = self._done, None
        if len(frames) == 1:
            f = frames[0]
            if (f.width, f.height) == self._size:
                frames, chunks = None, f.chunks
            else:
                whole = self._whole(f)
                size = len(assemble(self._size, None, frames, self._params()))
                if disk_size(whole) < size:
                    frames, chunks = None, whole
        return assemble(self._size, chunks, frames, self._params(), icc, exif, xmp)

    def _params(self) -> bytes:
        return pack("<IH", self._background, self._loop)

    def _whole(self, f: Frame) -> list:
        """A lone frame that covers part of the canvas, coded again as all of it."""
        data = assemble((f.width, f.height), f.chunks)
        pin, file = Pinned(data), Demux(data)
        px = decode_frame(data, pin.ptr, file.frames[0])
        full = Buffer(self._bytes)
        check(lib.ti_webp_compose(
            None, 0, 0, 0, 0, 0, 0, px.ptr, f.width * f.height * 4, f.x, f.y, f.width, f.height, 0, *self._size,
            full.unread(), self._bytes))
        how = self._last_how
        try:
            chunks = encode(full.ptr, *self._size, 1, how)
            if self._mixed:
                other = encode(full.ptr, *self._size, 1, (1 - how[0], *how[1:]))
                chunks = other if disk_size(other) < disk_size(chunks) else chunks
        except Failure:
            raise RuntimeError("ERROR assembling WebP: -2.") from None
        return chunks


def integer(v) -> int:
    """An `int` argument to a C function that doesn't check its range."""
    return index(v) & 0xFFFFFFFF
