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
_TINY = 1 << 12  # coded before a thread would have started
# So many small frames wait from a possible key frame on, since what it takes is compared before the next
# is decided. All of them are coded meanwhile.
_LAG = 5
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


class _Incoming:
    """A frame as it came in. `rects` are where it differs from `before`; `delta` is it as a change to
    that and `keys` as a key frame, if those were started on early."""

    __slots__ = ("canvas", "how", "duration", "before", "rects", "delta", "keys")

    def __init__(self, canvas, how, duration):
        self.canvas, self.how, self.duration = canvas, how, duration
        self.before = self.rects = self.delta = self.keys = None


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
        # Frames nothing is decided about yet, the last canvas among them that changed anything, and how
        # far that will be from a key frame.
        self._queue: deque[_Incoming] = deque()
        self._newest, self._newest_since = None, 0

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
            self._settle(0)
            if self._first or self._gap(timestamp) is not None:
                if self._first:
                    self._first_time = timestamp
                else:
                    self._extend(self._gap(timestamp))
                self._null, self._last_time = True, timestamp
            return
        s = image_of(capsule)
        how = config(lossless, quality, alpha_quality, method)
        ptr, alpha = pixels(s)
        duration = 0
        if self._first:
            self._first_time = timestamp
        elif (duration := self._gap(timestamp)) is None:
            raise RuntimeError("ERROR adding frame: timestamps must be non-decreasing.")
        w, h = self._size
        fits = (s.xsize, s.ysize) == (w, h) and w <= WIDEST and h <= WIDEST
        wait = fits and not self._first and w * h <= _SMALL
        if not wait:
            self._settle(0)
            if not self._first:
                self._extend(duration)
        if (s.xsize, s.ysize) != (w, h):
            raise RuntimeError("ERROR adding frame: Invalid frame dimensions.")
        if not fits:
            raise self._sorry(BAD_DIMENSION)
        now = Buffer(self._bytes)
        check(lib.ti_webp_canvas(ptr, self._bytes, w, h, alpha, now.unread(), self._bytes))
        item = _Incoming(now, how, duration)
        if wait:
            self._look_ahead(item)
            self._queue.append(item)
            self._settle(_LAG if any(i.keys for i in self._queue) else 0)
        else:
            self._decide(item)
        self._last_time = timestamp

    def _gap(self, timestamp: int) -> int | None:
        """How long the last frame shows if the next comes at `timestamp`. None if that can't be."""
        duration = (timestamp - self._last_time) & 0xFFFFFFFF
        return duration if duration < _MAX_DURATION else None

    @staticmethod
    def _sorry(code: int) -> RuntimeError:
        return RuntimeError(f"ERROR adding frame. WebPEncodingError: {code}.")

    def _look_ahead(self, item: _Incoming) -> None:
        """Starts on what will be needed. Whether a frame may become a key frame depends only on how many
        came since the last chance. The frames after such a one wait until its size is known."""
        if not self._queue:
            self._newest, self._newest_since = self._prev, self._since_key
        item.before = self._newest
        if item.before is None:
            return
        item.rects = self._rects(item.before, item.canvas, False, True, item.how[1])
        if self._nothing_new(item.rects, item.how[0]):
            return
        self._newest = item.canvas
        self._newest_since += 1
        if self._newest_since > self._kmin:
            whole = (0, 0, *self._size)
            item.keys = list(self._candidates(False, None, item.canvas, (whole, whole), item.how, True))
            if self._newest_since >= self._kmax:
                self._newest_since = 0
        if item.keys or any(i.keys for i in self._queue):
            item.delta = list(self._candidates(False, item.before, item.canvas, item.rects, item.how, False))

    def _settle(self, most: int) -> None:
        """Decides about frames until only `most` are waiting."""
        while len(self._queue) > most:
            item = self._queue.popleft()
            self._extend(item.duration)
            self._decide(item)

    def _decide(self, item: _Incoming) -> None:
        try:
            self._cache(item)
        except Failure as e:
            raise self._sorry(e.args[0]) from None
        self._flush_frames()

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

    def _cache(self, item: _Incoming) -> None:
        """`CacheFrame`: codes the frame, twice when it may become a key frame."""
        slot = _Slot()
        self._waiting.append(slot)
        self._last_how = item.how
        count = len(self._waiting)
        try:
            if self._first:
                slot.key = slot.sub = self._code(item, True)
                slot.is_key = True
                self._flush = self._since_key = 0
                self._undecided = False
            else:
                self._since_key += 1
                slot.sub = self._code(item, False)
                if slot.sub is None:  # nothing changed
                    self._waiting.pop()
                    self._since_key -= 1
                    self._seen += 1
                    return
                if self._since_key <= self._kmin:
                    self._flush, self._undecided = count - 1, False
                else:
                    self._consider_key(slot, item, count)
        except Failure:
            self._waiting.pop()
            if not self._first:
                self._since_key -= 1
            raise
        self._prev, self._first = item.canvas, False
        self._seen += 1

    def _consider_key(self, slot: _Slot, item: _Incoming, count: int) -> None:
        sub_rect = self._rect
        slot.key = self._code(item, True)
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

    def _nothing_new(self, rects, lossless) -> bool:
        return ((lossless or self._mixed) and not rects[0][2]) or ((not lossless or self._mixed) and not rects[1][2])

    def _code(self, item: _Incoming, key: bool) -> Frame | None:
        """`SetFrame`: the smallest of the ways to store this frame, or None if it shows nothing new."""
        now, how, prev = item.canvas, item.how, self._prev
        if prev is None:
            prev = Buffer(self._bytes, zero=True)
        lossless, quality = how[0], how[1]
        if not key and item.rects and item.before is prev:
            rects = item.rects
        else:
            rects = self._rects(prev, now, key, not self._first, quality)
        if self._nothing_new(rects, lossless):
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
        ways = []
        for clear, base, two in tries:
            early = item.keys if key else item.delta if two is item.rects else None
            ways += early or self._candidates(clear, base, now, two, how, key)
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
        if w * h > _SMALL or w * h < _TINY:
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
        self._settle(0)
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
