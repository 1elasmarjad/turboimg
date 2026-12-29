"""`Buffer` and the base of `ImagingCore` in Python, for when the C connector isn't there. With it, its
own versions are used (`src/images.h`): these two are made by every operation. Keep both alike."""
from __future__ import annotations

import ctypes
import os
import threading

from . import storage
from .modes import MODES, Palette
from .native import lib

LIMIT = int(os.environ.get("TURBOIMG_POOL_MB", "256")) << 20
_MIN_POOLED = 1 << 14
THREADS_PAY = 3 << 20  # below this, one core copies faster than others wake up
_new_block = ctypes.pythonapi.PyByteArray_FromStringAndSize
_new_block.restype, _new_block.argtypes = ctypes.py_object, (ctypes.c_void_p, ctypes.c_ssize_t)
_free: dict[int, list[tuple[bytearray, int]]] = {}
_held = 0
_lock = threading.Lock()
_clearing = threading.Lock()


def _size_class(n: int) -> int:
    """Rounds up to one of 8 steps per power of two, so a buffer wastes at most 12.5%."""
    if n <= _MIN_POOLED:
        return n
    step = 1 << (n.bit_length() - 4)
    return (n + step - 1) & -step


class Lease:
    """One share of a buffer, given back when this object dies."""

    __slots__ = ("buf",)

    def __init__(self, buf: Buffer):
        buf.shares += 1
        self.buf = buf

    def __del__(self):
        self.buf.shares -= 1


class Buffer:
    """A 64-byte aligned block. `ptr` is stable for its lifetime.

    A block that should start as zeros is only cleared when somebody asks for `ptr`. A decoder about to
    fill all of it takes `unread()` instead and saves the pass.
    """

    __slots__ = ("_ptr", "_blank", "nbytes", "shares", "stable", "_raw", "_cls", "owner", "waiting")

    def __init__(self, nbytes: int, zero: bool = False):
        global _held
        if nbytes > 1 << 48:  # ctypes would cut it to 64 bits
            raise MemoryError
        self.nbytes = nbytes
        self.shares = 1  # images that point here; see ImagingCore.wptr
        self.owner = None
        self.waiting = None  # images that will read this later, see view.py
        self.stable = True  # False when someone else can write this memory
        self._blank = False
        cls = self._cls = _size_class(nbytes)
        if cls > _MIN_POOLED:
            with _lock:
                bucket = _free.get(cls)
                if bucket:
                    self._raw, self._ptr = bucket.pop()
                    _held -= cls
                else:
                    bucket = None
            if bucket is None:
                # `bytearray(n)` would clear the block on this thread, touching every new page.
                raw = _new_block(None, cls + 64)
                self._raw, self._ptr = raw, (ctypes.addressof(ctypes.c_char.from_buffer(raw)) + 63) & -64
            self._blank = zero
            return
        raw = bytearray(cls + 64)
        base = ctypes.addressof(ctypes.c_char.from_buffer(raw))
        self._raw, self._ptr = raw, (base + 63) & -64

    @property
    def ptr(self) -> int:
        if self._blank:
            with _clearing:
                if self._blank:
                    _clear(self._ptr, self.nbytes)
                    self._blank = False
        return self._ptr

    def unread(self) -> int:
        """`ptr` for a caller that writes every byte before anyone reads."""
        self._blank = False
        return self._ptr

    @classmethod
    def borrowed(cls, ptr: int, nbytes: int, owner: object) -> Buffer:
        """Wraps memory someone else owns (an mmap, an arrow array); `owner` keeps it alive."""
        self = object.__new__(cls)
        self._blank, self.waiting = False, None
        self._ptr, self.nbytes, self.shares, self._raw, self._cls, self.owner = ptr, nbytes, 2, None, 0, owner
        self.stable = False
        return self

    def part(self, offset: int, nbytes: int) -> Buffer:
        """A window onto this buffer, for images that are some of its rows. Whoever writes first
        gets their own copy."""
        part = Buffer.borrowed(self.ptr + offset, nbytes, Lease(self))
        part.stable = True
        return part

    def __del__(self):
        global _held
        cls = getattr(self, "_cls", 0)
        if cls > _MIN_POOLED and self._raw is not None and _lock is not None:
            # `with` could deadlock if the collector ran this while we hold the lock.
            if cls <= LIMIT and _lock.acquire(blocking=False):
                try:
                    # Sizes nobody asked for in a while make room. Otherwise a program that moves on to
                    # other pictures would never get to reuse memory again.
                    while _held + cls > LIMIT:
                        old = next(iter(_free))
                        if _free[old]:
                            _free[old].pop()
                            _held -= old
                        if not _free[old]:
                            del _free[old]
                    bucket = _free.pop(cls, [])
                    bucket.append((self._raw, self._ptr))
                    _free[cls] = bucket  # last again
                    _held += cls
                finally:
                    _lock.release()


def _clear(ptr: int, n: int) -> None:
    if n < THREADS_PAY:
        ctypes.memset(ptr, 0, n)
    else:
        lib.ti_fill(0, 1, 0, None, 0, 0, ptr, n, 4096, 4096, n // 4096)
        ctypes.memset(ptr + n // 4096 * 4096, 0, n % 4096)


def clear() -> None:
    global _held
    with _lock:
        _free.clear()
        _held = 0


def held() -> int:
    return _held


class Core:
    __slots__ = ("mode", "size", "xsize", "ysize", "type", "bands", "pixelsize", "linesize", "buf",
                 "palette", "readonly", "plan", "cells", "layout", "cview", "__weakref__")

    def __init__(self, mode: str, size: tuple[int, int], zero: bool = True, buf: Buffer | None = None,
                 plan=None):
        try:
            self.type, self.bands, px = MODES[mode]
        except KeyError:
            raise ValueError("unrecognized image mode") from None
        x, y = size
        if x < 0 or y < 0:
            raise ValueError("bad image size")
        if x > (2**31 - 1) // 4 - 1:
            raise MemoryError
        self.mode, self.xsize, self.ysize, self.size = mode, x, y, (x, y)
        self.pixelsize, self.linesize = px, x * px
        self.palette = Palette("RGB") if mode in ("P", "PA") else None
        self.readonly = 0
        self.plan = plan  # work not done yet; `buf` is missing until someone asks for it
        if plan is None:
            self.buf = Buffer(x * px * y, zero) if buf is None else buf
        self.cells = None  # views for single-pixel access, made on first use
        self.layout = storage.describe(x * px, y) if storage.watching else None

    def __getattr__(self, name):
        if name == "buf" and self.plan is not None:
            from .plan import run

            return run(self)
        raise AttributeError(f"'ImagingCore' object has no attribute {name!r}")

    @property
    def nbytes(self) -> int:
        return self.linesize * self.ysize

    @property
    def rptr(self) -> int:
        """Address for reading."""
        return self.buf.ptr

    def like(self, mode: str | None = None, size: tuple[int, int] | None = None) -> Core:
        """A new image to write a result into. Its pixels start undefined."""
        return type(self)(mode or self.mode, size or self.size, zero=False)

    def __del__(self):
        plan = getattr(self, "plan", None)
        if plan is not None:
            plan.drop()
            return
        buf = getattr(self, "buf", None)
        if buf is not None:
            buf.shares -= 1
