"""Pixel memory. Freed buffers are kept for reuse: a fresh 8 MB allocation costs about 2,000 page
faults, which is more than most kernels take to run."""
from __future__ import annotations

import ctypes
import os
import threading

_LIMIT = int(os.environ.get("TURBOIMG_POOL_MB", "256")) << 20
_MIN_POOLED = 1 << 14
_free: dict[int, list[tuple[bytearray, int]]] = {}
_held = 0
_lock = threading.Lock()

# glibc hands freed memory back to the kernel until it has seen one big block freed. Without this, the
# engine's work buffers cost page faults on every call: 60 us for a blur that takes 10.
bytearray(1 << 24)


def _size_class(n: int) -> int:
    """Rounds up to one of 8 steps per power of two, so a buffer wastes at most 12.5%."""
    if n <= _MIN_POOLED:
        return n
    step = 1 << (n.bit_length() - 4)
    return (n + step - 1) & -step


class Buffer:
    """A 64-byte aligned block. `ptr` is stable for its lifetime."""

    __slots__ = ("ptr", "nbytes", "shares", "_raw", "_cls", "owner")

    def __init__(self, nbytes: int, zero: bool = False):
        global _held
        self.nbytes = nbytes
        self.shares = 1  # images that point here; see ImagingCore.wptr
        self.owner = None
        cls = self._cls = _size_class(nbytes)
        if cls > _MIN_POOLED:
            with _lock:
                bucket = _free.get(cls)
                if bucket:
                    self._raw, self.ptr = bucket.pop()
                    _held -= cls
                else:
                    bucket = None
            if bucket is not None:
                if zero:
                    ctypes.memset(self.ptr, 0, nbytes)
                return
        raw = bytearray(cls + 64)
        base = ctypes.addressof(ctypes.c_char.from_buffer(raw))
        self._raw, self.ptr = raw, (base + 63) & -64

    @classmethod
    def borrowed(cls, ptr: int, nbytes: int, owner: object) -> Buffer:
        """Wraps memory someone else owns (an mmap, an arrow array); `owner` keeps it alive."""
        self = object.__new__(cls)
        self.ptr, self.nbytes, self.shares, self._raw, self._cls, self.owner = ptr, nbytes, 2, None, 0, owner
        return self

    def __del__(self):
        global _held
        cls = getattr(self, "_cls", 0)
        if cls > _MIN_POOLED and self._raw is not None and _lock is not None:
            # `with` could deadlock if the collector ran this while we hold the lock.
            if _held + cls <= _LIMIT and _lock.acquire(blocking=False):
                try:
                    _free.setdefault(cls, []).append((self._raw, self.ptr))
                    _held += cls
                finally:
                    _lock.release()


def clear() -> None:
    global _held
    with _lock:
        _free.clear()
        _held = 0


def held() -> int:
    return _held
