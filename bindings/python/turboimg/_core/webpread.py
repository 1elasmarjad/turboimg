"""WebPAnimDecoder: a WebP file's frames, each as the whole canvas."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from .buffers import Buffer, Lease, copy
from .image import ImagingCore
from .native import OK, check, lib
from .pointers import Pinned, raw_bytes
from .webpfile import Broken, Demux, Frame, Short, headers

_HEAD = lib.ti_webp_headroom()
_HEAD_LOSSLESS = lib.ti_webp_lossless_headroom()
# Whoever asks for a second frame usually wants the rest, so up to that many are decoded ahead, as long
# as they stay under this many pixels together. A frame bigger than `_SMALL` keeps enough cores busy by
# itself.
_AHEAD, _HELD, _SMALL = 16, 1 << 22, 1 << 20
_THREADS = 4
# About what a frame takes, in nanoseconds: one per pixel and 16 per byte. Below this a thread is no help.
_WORTH_A_THREAD = 1 << 18


def decode_frame(b: bytes, base: int, f: Frame) -> Buffer | None:
    """One frame's own pixels, RGBA. None when its data is damaged. `base` is the address of `b`."""
    try:
        info = headers(b, f.start, f.end, True)
    except (Broken, Short):
        return None
    w, h, at = f.width, f.height, info.image
    head = _HEAD_LOSSLESS if info.lossless else _HEAD
    n = (h + head) * w * 4
    room = Buffer(n)
    if info.lossless:
        ok = lib.ti_webp_lossless_decode(base + at, f.end - at, w, h, 0, room.unread(), n)
    else:
        a0, a1 = info.alph or (0, 0)
        ok = lib.ti_webp_lossy_decode(base + at, f.end - at, base + a0, a1 - a0, w, h, room.unread(), n)
    if ok != OK:
        return None
    out = room.part(head * w * 4, w * h * 4)
    out.shares = 1  # nobody else sees the rest of `room`, so writing in place is fine
    return out


class WebPAnimDecoder:
    def __init__(self, data):
        if not isinstance(data, bytes):
            raise TypeError(f"argument 1 must be bytes, not {type(data).__name__}")
        try:
            info = headers(data, 0, len(data), False)
            self._file = Demux(data)
        except (Broken, Short):
            raise OSError("could not create decoder object") from None
        self._b, self._pin = data, Pinned(data)
        self._mode = "RGBA" if info.alpha else "RGBX"
        self._pool, self._early = None, {}
        self.reset()

    def get_info(self):
        f = self._file
        return f.size, f.loop, f.background, len(f.frames), self._mode

    def get_chunk(self, name: str):
        return self._file.chunk(name.encode())

    def reset(self) -> None:
        self._at, self._time = 0, 0
        self._early.clear()
        self._canvas = self._last = None  # the canvas as shown, and the frame that made it
        self._was_key = False

    def _decode(self, i: int) -> Buffer | None:
        """Frame `i`, with the next few started on when this isn't the first."""
        frames, early = self._file.frames, self._early
        fresh, held = [], 0
        for k in range(i, min(i + 1 + _AHEAD, len(frames)) if i else 0):
            n = frames[k].width * frames[k].height
            held += n
            if held > _HELD and k > i:
                break
            if k not in early and n <= _SMALL and n + (frames[k].end - frames[k].start) * 16 > _WORTH_A_THREAD:
                fresh.append(k)
        # The caller decodes frame `i` itself if nobody has started on it. Long frames go first, since the
        # rest fit beside them.
        fresh.sort(key=lambda k: frames[k].start - frames[k].end)
        for k in fresh:
            if k != i:
                self._pool = self._pool or ThreadPoolExecutor(_THREADS)
                early[k] = self._pool.submit(decode_frame, self._b, self._pin.ptr, frames[k])
        now = early.pop(i, None)
        return now.result() if now else decode_frame(self._b, self._pin.ptr, frames[i])

    def advance(self) -> tuple[Buffer, int]:
        """The next canvas and the time it stops showing."""
        file, i = self._file, self._at
        if i >= len(file.frames):
            raise OSError("failed to read next frame")
        (w, h), f, last = file.size, file.frames[i], self._last
        full = (f.width, f.height) == (w, h)
        key = (
            last is None or (full and not (f.alpha and f.blend))
            or (last.clear and ((last.width, last.height) == (w, h) or self._was_key))
        )
        canvas = self._decode(i)
        if canvas is None:
            raise OSError("failed to read next frame")
        if not (key and full):
            canvas = self._compose(canvas, f, key)
        self._at, self._time, self._was_key = i + 1, self._time + f.duration, key
        self._last = f
        # The next frame is built on this one, so a change to the caller's image must not reach it.
        self._canvas = Lease(canvas) if len(file.frames) > 1 else None
        return canvas, self._time

    def _compose(self, pixels: Buffer, f: Frame, key: bool) -> Buffer:
        w, h = self._file.size
        n, out = w * h * 4, Buffer(w * h * 4)
        last, prev = self._last, None if key else self._canvas.buf
        hole = (0, 0, 0, 0, 0) if key else (last.x, last.y, last.width, last.height, int(last.clear))
        check(lib.ti_webp_compose(
            prev.ptr if prev else None, n if prev else 0, *hole, pixels.ptr, f.width * f.height * 4,
            f.x, f.y, f.width, f.height, int(f.blend and not key), w, h, out.unread(), n))
        return out

    def get_next(self):
        canvas, time = self.advance()
        data, ptr = raw_bytes(canvas.nbytes)
        copy(ptr, canvas.ptr, canvas.nbytes)
        return data, time

    @staticmethod
    def show(im: ImagingCore, canvas: Buffer) -> None:
        """Hands a canvas from `advance` to an image, without a copy."""
        im.adopt(canvas)
        canvas.shares -= 1  # ours
