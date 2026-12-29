"""What Pillow's `display.c` does on Windows: screen and clipboard grabs, bitmaps for windows and printers, a small
window class, and playing metafiles. All of it is GDI's work, so these are direct calls to Windows.
"""
from __future__ import annotations

import ctypes
import sys
import time
import traceback
from ctypes import POINTER, Structure, WINFUNCTYPE, byref, c_char_p, c_int, c_int32, c_size_t, c_ssize_t, c_uint, c_uint16, c_uint32, c_void_p, sizeof
from operator import index

from .native import check, lib
from .pointers import Pinned, raw_bytes
from .raw import find_packer

_SRCCOPY, _CAPTUREBLT = 0x00CC0020, 0x40000000
_HORZRES, _VERTRES, _BITSPIXEL, _RASTERCAPS = 8, 10, 12, 38
_RC_PALETTE, _RC_STRETCHDIB = 0x0100, 0x2000


class _Rect(Structure):
    _fields_ = [(n, c_int32) for n in ("left", "top", "right", "bottom")]


class _CoreHeader(Structure):
    _fields_ = [("size", c_uint32), ("width", c_uint16), ("height", c_uint16), ("planes", c_uint16), ("bits", c_uint16)]


class _BitmapInfo(Structure):
    _fields_ = [
        ("size", c_uint32), ("width", c_int32), ("height", c_int32), ("planes", c_uint16), ("bits", c_uint16),
        ("compression", c_uint32), ("image", c_uint32), ("xppm", c_int32), ("yppm", c_int32), ("used", c_uint32),
        ("important", c_uint32), ("colors", c_uint32 * 256),
    ]


class _LogPalette(Structure):
    _fields_ = [("version", c_uint16), ("count", c_uint16), ("entries", c_uint32 * 256)]


class _Paint(Structure):
    _fields_ = [("hdc", c_void_p), ("erase", c_int), ("area", _Rect), ("restore", c_int), ("update", c_int), ("reserved", ctypes.c_byte * 32)]


class _Message(Structure):
    _fields_ = [("hwnd", c_void_p), ("message", c_uint), ("wparam", c_size_t), ("lparam", c_ssize_t), ("time", c_uint32), ("x", c_int32), ("y", c_int32)]


_WindowProc = WINFUNCTYPE(c_ssize_t, c_void_p, c_uint, c_size_t, c_ssize_t)
_RecordProc = WINFUNCTYPE(c_int, c_void_p, c_void_p, c_void_p, c_int, c_ssize_t)


class _WindowClass(Structure):
    _fields_ = [
        ("style", c_uint), ("proc", _WindowProc), ("extra", c_int), ("window_extra", c_int), ("instance", c_void_p),
        ("icon", c_void_p), ("cursor", c_void_p), ("background", c_void_p), ("menu", c_char_p), ("name", c_char_p),
    ]


def _declare(library: str, table: dict) -> dict:
    # A private handle: `ctypes.windll` is shared, and other code sets its own argument types there.
    dll = ctypes.WinDLL(library)
    found = {}
    for name, (result, *arguments) in table.items():
        f = getattr(dll, name, None)
        if f is not None:
            f.restype, f.argtypes = result, arguments
        found[name] = f
    return found


_P, _I, _U = c_void_p, c_int, c_uint32
_gdi = type("gdi32", (), {k: staticmethod(v) for k, v in _declare("gdi32", {
    "CreateDCW": (_P, ctypes.c_wchar_p, _P, _P, _P),
    "CreateCompatibleDC": (_P, _P),
    "DeleteDC": (_I, _P),
    "GetDeviceCaps": (_I, _P, _I),
    "CreateCompatibleBitmap": (_P, _P, _I, _I),
    "CreateDIBSection": (_P, _P, _P, _U, POINTER(_P), _P, _U),
    "SelectObject": (_P, _P, _P),
    "DeleteObject": (_I, _P),
    "BitBlt": (_I, _P, _I, _I, _I, _I, _P, _I, _I, _U),
    "StretchBlt": (_I, _P, _I, _I, _I, _I, _P, _I, _I, _I, _I, _U),
    "StretchDIBits": (_I, _P, _I, _I, _I, _I, _I, _I, _I, _I, _P, _P, _U, _U),
    "GetDIBits": (_I, _P, _P, _U, _U, _P, _P, _U),
    "SetDIBColorTable": (_U, _P, _U, _U, _P),
    "GetSystemPaletteEntries": (_U, _P, _U, _U, _P),
    "CreatePalette": (_P, _P),
    "SelectPalette": (_P, _P, _P, _I),
    "RealizePalette": (_U, _P),
    "GetStockObject": (_P, _I),
    "GdiFlush": (_I,),
    "SetWinMetaFileBits": (_P, _U, _P, _P, _P),
    "SetEnhMetaFileBits": (_P, _U, _P),
    "EnumEnhMetaFile": (_I, _P, _P, _RecordProc, _P, _P),
    "PlayEnhMetaFileRecord": (_I, _P, _P, _P, _U),
    "DeleteEnhMetaFile": (_I, _P),
}).items()})
_user = type("user32", (), {k: staticmethod(v) if v else None for k, v in _declare("user32", {
    "GetDC": (_P, _P),
    "ReleaseDC": (_I, _P, _P),
    "GetSystemMetrics": (_I, _I),
    "GetClientRect": (_I, _P, _P),
    "GetWindowRect": (_I, _P, _P),
    "FillRect": (_I, _P, _P, _P),
    "SetThreadDpiAwarenessContext": (_P, _P),  # Windows 10 1607 and later, like the next one
    "GetWindowDpiAwarenessContext": (_P, _P),
    "OpenClipboard": (_I, _P),
    "CloseClipboard": (_I,),
    "EnumClipboardFormats": (_U, _U),
    "RegisterClipboardFormatW": (_U, ctypes.c_wchar_p),
    "GetClipboardData": (_P, _U),
    "DefWindowProcA": (c_ssize_t, _P, _U, c_size_t, c_ssize_t),
    "RegisterClassA": (c_uint16, _P),
    "CreateWindowExA": (_P, _U, c_char_p, c_char_p, _U, _I, _I, _I, _I, _P, _P, _P, _P),
    "LoadIconA": (_P, _P, _P),
    "LoadCursorA": (_P, _P, _P),
    "ShowWindow": (_I, _P, _I),
    "SetForegroundWindow": (_I, _P),
    "BeginPaint": (_P, _P, _P),
    "EndPaint": (_I, _P, _P),
    "InvalidateRect": (_I, _P, _P, _I),
    "GetMessageA": (_I, _P, _P, _U, _U),
    "TranslateMessage": (_I, _P),
    "DispatchMessageA": (c_ssize_t, _P),
}).items()})
_kernel = type("kernel32", (), {k: staticmethod(v) for k, v in _declare("kernel32", {
    "GlobalLock": (_P, _P),
    "GlobalUnlock": (_I, _P),
    "GlobalSize": (c_size_t, _P),
    "GetModuleHandleW": (_P, _P),
}).items()})


def _handle(value) -> int:
    return index(value) & (2 ** (8 * sizeof(c_void_p)) - 1)


def _core_header(width: int, height: int) -> _CoreHeader:
    return _CoreHeader(sizeof(_CoreHeader), width, height, 1, 24)


def display_mode() -> tuple[str, tuple[int, int]]:
    dc = _gdi.CreateCompatibleDC(None)
    try:
        if _gdi.GetDeviceCaps(dc, _RASTERCAPS) & _RC_PALETTE:
            mode = "P"
        else:
            mode = "1" if _gdi.GetDeviceCaps(dc, _BITSPIXEL) == 1 else "RGB"
        return mode, (_gdi.GetDeviceCaps(dc, _HORZRES), _gdi.GetDeviceCaps(dc, _VERTRES))
    finally:
        _gdi.DeleteDC(dc)


class ImagingDisplay:
    """A bitmap in Windows' own layout: rows bottom up, each padded to four bytes, colours as B, G, R."""

    __slots__ = ("mode", "size", "_dc", "_bitmap", "_before", "_info", "_bits", "_palette", "_pixel", "_line")

    def __init__(self, mode: str, size: tuple[int, int]):
        self._dc = self._bitmap = self._palette = None
        width, height = map(index, size)
        if mode not in ("1", "L", "RGB"):
            raise ValueError("image has wrong mode")
        self.mode, self.size = mode, (width, height)
        self._pixel = 3 if mode == "RGB" else 1
        self._line = (width * self._pixel + 3) & -4
        self._info = info = _BitmapInfo(40, width, height, 1, self._pixel * 8)
        self._dc = _gdi.CreateCompatibleDC(None)
        bits = c_void_p()
        if self._dc:
            self._bitmap = _gdi.CreateDIBSection(self._dc, byref(info), 0, byref(bits), None, 0)
        if not self._bitmap:
            raise MemoryError
        self._bits = bits.value
        self._before = _gdi.SelectObject(self._dc, self._bitmap)
        if self._pixel == 1:
            info.colors[:] = [i * 0x010101 for i in range(256)]
            _gdi.SetDIBColorTable(self._dc, 0, 256, info.colors)
        if mode != "1" and display_mode()[0] == "P":
            self._palette = self._screen_palette()

    def _screen_palette(self):
        """For 256-colour screens: the system's colours, with the free slots set to a grey ramp or a colour cube."""
        pal = _LogPalette(0x300, 256)
        _gdi.GetSystemPaletteEntries(self._dc, 0, 256, pal.entries)
        if self.mode == "L":
            ours = [i * 0x010101 for i in range(10, 246)]
        else:
            ours = [r | g << 8 | b << 16 for r in range(0, 256, 37) for g in range(0, 256, 32) for b in range(0, 256, 64)]
        # The cube has 224 colours and the ramp 236, so both fit after the ten reserved slots.
        pal.entries[10:10 + len(ours)] = ours
        return _gdi.CreatePalette(byref(pal))

    def __del__(self):
        if self._palette:
            _gdi.DeleteObject(self._palette)
        if self._bitmap:
            _gdi.SelectObject(self._dc, self._before)
            _gdi.DeleteObject(self._bitmap)
        if self._dc:
            _gdi.DeleteDC(self._dc)

    def expose(self, hdc: int) -> None:
        hdc = _handle(hdc)
        if self._palette:
            _gdi.SelectPalette(hdc, self._palette, 0)
        _gdi.BitBlt(hdc, 0, 0, *self.size, self._dc, 0, 0, _SRCCOPY)

    def draw(self, hdc: int, dst, src) -> None:
        hdc = _handle(hdc)
        x0, y0, x1, y1 = map(index, dst)
        u0, v0, u1, v1 = map(index, src)
        to, of = (x0, y0, x1 - x0, y1 - y0), (u0, v0, u1 - u0, v1 - v0)
        if _gdi.GetDeviceCaps(hdc, _RASTERCAPS) & _RC_STRETCHDIB:
            _gdi.StretchDIBits(hdc, *to, *of, self._bits, byref(self._info), 0, _SRCCOPY)
            return
        if self._palette:
            _gdi.SelectPalette(hdc, self._palette, 0)
        _gdi.StretchBlt(hdc, *to, self._dc, *of, _SRCCOPY)

    def paste(self, im, box=(0, 0, 0, 0)) -> None:
        x0, y0, x1, y1 = map(index, box)
        w, h = im.size
        if x1 <= x0:
            x1 = x0 + w
        elif x1 - x0 != w:
            raise ValueError("images do not match")
        if x0 < 0:
            raise ValueError("left box co-ordinate cannot be negative")
        if x1 > self.size[0]:
            raise ValueError("right box co-ordinate outside bitmap image")
        if y1 <= y0:
            y1 = y0 + h
        elif y1 - y0 != h:
            raise ValueError("images do not match")
        if y0 < 0:
            raise ValueError("upper box co-ordinate cannot be negative")
        if y1 > self.size[1]:
            raise ValueError("lower box co-ordinate outside bitmap image")
        if im.pixelsize != (4 if self._pixel == 3 else 1):
            raise ValueError("image has wrong mode")
        if not w or not h:
            return
        op, _ = find_packer("RGB", "BGR") if self._pixel == 3 else find_packer("L", "L")
        at, line = self._bits + self._line * (self.size[1] - y1), self._line
        whole = w == self.size[0]
        # The engine writes whole padded rows, which would spoil what lies beside a narrower image.
        rows = None if whole else ctypes.create_string_buffer(line * h)
        out = at if whole else ctypes.addressof(rows)
        check(lib.ti_pack(op, im.buf.ptr, im.linesize * h, im.linesize, out, line * h, line, w, h, 1))
        if not whole:
            for y in range(0, line * h, line):
                ctypes.memmove(at + y + x0 * self._pixel, out + y, w * self._pixel)

    def query_palette(self, hdc: int) -> int:
        hdc = _handle(hdc)
        if not self._palette:
            return 0
        now = _gdi.SelectPalette(hdc, self._palette, 0)
        changed = _gdi.RealizePalette(hdc)
        _gdi.SelectPalette(hdc, now, 0)
        return changed

    def getdc(self, window: int) -> int:
        dc = _user.GetDC(_handle(window))
        if not dc:
            raise OSError("cannot create dc")
        return dc

    def releasedc(self, window: int, dc: int) -> None:
        _user.ReleaseDC(_handle(window), _handle(dc))

    def frombytes(self, data) -> None:
        pin = Pinned(data)
        if pin.nbytes != self.size[1] * self._line:
            raise ValueError("wrong size")
        ctypes.memmove(self._bits, pin.ptr, pin.nbytes)

    def tobytes(self) -> bytes:
        return ctypes.string_at(self._bits, self.size[1] * self._line)


def _screen_area(screen, screens: int, window: int) -> tuple[int, int, int, int]:
    """The part to grab, in real pixels: scaling is off for this thread while Windows is asked."""
    aware = _user.SetThreadDpiAwarenessContext
    before = None
    if aware is not None:
        if screens == -1 and _user.GetWindowDpiAwarenessContext is not None:
            before = _user.GetWindowDpiAwarenessContext(window)
        before = aware(before or c_void_p(-3))  # -3: per-monitor aware
    try:
        if screens == 1:
            return tuple(map(_user.GetSystemMetrics, (76, 77, 78, 79)))  # the box around all monitors
        if screens == -1:
            rect = _Rect()
            found = _user.GetClientRect(window, byref(rect))
            return 0, 0, rect.right if found else -1, rect.bottom
        return 0, 0, _gdi.GetDeviceCaps(screen, _HORZRES), _gdi.GetDeviceCaps(screen, _VERTRES)
    finally:
        if aware is not None:
            aware(before)


def grabscreen_win32(include_layered_windows: int = 0, screens: int = 0, window: int = 0):
    window = _handle(window)
    screen = _user.GetDC(window) if screens == -1 else _gdi.CreateDCW("DISPLAY", None, None, None)
    if screens == -1 and not screen:
        raise OSError("unable to get device context for handle")
    copy = _gdi.CreateCompatibleDC(screen)
    bitmap = None
    try:
        x, y, width, height = _screen_area(screen, screens, window)
        if width != -1:
            bitmap = _gdi.CreateCompatibleBitmap(screen, width, height)
        if not bitmap or not _gdi.SelectObject(copy, bitmap):
            raise OSError("screen grab failed")
        how = _SRCCOPY | (_CAPTUREBLT if include_layered_windows else 0)
        if not _gdi.BitBlt(copy, 0, 0, width, height, screen, x, y, how):
            raise OSError("screen grab failed")
        data, ptr = raw_bytes(height * ((width * 3 + 3) & -4))
        if not _gdi.GetDIBits(copy, bitmap, 0, height, ptr, byref(_core_header(width, height)), 0):
            raise OSError("screen grab failed")
        return (x, y), (width, height), data
    finally:
        if bitmap:
            _gdi.DeleteObject(bitmap)
        _gdi.DeleteDC(copy)
        if screens == -1:
            _user.ReleaseDC(window, screen)
        else:
            _gdi.DeleteDC(screen)


def grabclipboard_win32() -> tuple[str | None, bytes | None]:
    known = {8: "DIB", 17: "DIB", 15: "file", _user.RegisterClipboardFormatW("PNG"): "PNG"}
    if not _user.OpenClipboard(None):
        time.sleep(0.5)  # another program may be using it
        if not _user.OpenClipboard(None):
            raise OSError("failed to open clipboard")
    try:
        # Windows lists the formats in the order their owner prefers.
        kind = 0
        while kind := _user.EnumClipboardFormats(kind):
            held = _user.GetClipboardData(kind) if kind in known else None
            if held:
                try:
                    return known[kind], ctypes.string_at(_kernel.GlobalLock(held), _kernel.GlobalSize(held))
                finally:
                    _kernel.GlobalUnlock(held)
        return None, None
    finally:
        _user.CloseClipboard()


_WM_CREATE, _WM_DESTROY, _WM_SIZE, _WM_PAINT = 1, 2, 5, 15
_callbacks: dict[int, object] = {}
_open_windows = 0


def _tell(callback, *event) -> bool:
    try:
        callback(*event)
    except BaseException:  # nothing may escape into Windows
        if sys.stderr:
            sys.stderr.write(f"*** ImageWin: error in window {event[0]} callback:\n")
            traceback.print_exc()
        return False
    return True


@_WindowProc
def _window_proc(window, message, wparam, lparam):
    global _open_windows
    if message == _WM_CREATE:
        _open_windows += 1
    elif message == _WM_DESTROY:
        _open_windows -= 1
    callback = _callbacks.get(window)
    if callback is None or message not in (_WM_PAINT, _WM_SIZE, _WM_DESTROY):
        return _user.DefWindowProcA(window, message, wparam, lparam)
    if message == _WM_PAINT:
        paint, rect = _Paint(), _Rect()
        _user.BeginPaint(window, byref(paint))
        dc = _user.GetDC(window)
        _user.GetWindowRect(window, byref(rect))
        area, whole = paint.area, (dc, 0, 0, rect.right - rect.left, rect.bottom - rect.top)
        _tell(callback, "damage", area.left, area.top, area.right, area.bottom)
        _tell(callback, "clear", *whole)
        _tell(callback, "repair", *whole)
        _user.ReleaseDC(window, dc)
        _user.EndPaint(window, byref(paint))
    elif message == _WM_SIZE:
        if _tell(callback, "resize", lparam & 0xFFFF, lparam >> 16 & 0xFFFF):
            _user.InvalidateRect(window, None, 1)
    else:
        _tell(callback, "destroy")
        del _callbacks[window]
    return 0


# Not Pillow's "pilWindow": with both libraries loaded, the first to register a name would get every window.
_CLASS = b"turboimgWindow"


def createwindow(title: str, callback, width: int = 0, height: int = 0) -> int:
    default = -0x80000000  # let Windows choose
    here = _kernel.GetModuleHandleW(None)
    # Registering again fails and changes nothing.
    _user.RegisterClassA(byref(_WindowClass(
        0x40, _window_proc, 0, 0, here, _user.LoadIconA(here, 1), _user.LoadCursorA(None, 32512), None, None, _CLASS)))
    window = _user.CreateWindowExA(
        0, _CLASS, title.encode(), 0x00CF0000, default, default,
        width if width > 0 else default, height if height > 0 else default, None, None, None, None)
    if not window:
        raise OSError("failed to create window")
    _callbacks[window] = callback
    _user.ShowWindow(window, 1)
    _user.SetForegroundWindow(window)
    return window


def eventloop() -> None:
    message = _Message()
    while _open_windows and _user.GetMessageA(byref(message), None, 0, 0):
        _user.TranslateMessage(byref(message))
        _user.DispatchMessageA(byref(message))


@_RecordProc
def _play_record(dc, handles, record, count, _):
    _gdi.PlayEnhMetaFileRecord(dc, handles, record, count)
    return 1


def drawwmf(data: bytes, size: tuple[int, int], _box) -> bytes:
    width, height = map(index, size)
    # The bitmap header holds 16-bit sizes; a larger one would wrap and the copy below would run past the bitmap.
    if not (0 < width <= 65535 and 0 < height <= 65535):
        raise ValueError("invalid dimensions")
    meta = None
    if len(data) > 22 and data[:4] == b"\xd7\xcd\xc6\x9a":  # 22 bytes of "placeable" header come first
        meta = _gdi.SetWinMetaFileBits(len(data) - 22, data[22:], None, None)
    elif len(data) > 80 and data[:4] == b"\1\0\0\0" and data[40:44] == b" EMF":
        meta = _gdi.SetEnhMetaFileBits(len(data), data)
    if not meta:
        raise OSError("cannot load metafile")
    dc = _gdi.CreateCompatibleDC(None)
    bits, bitmap = c_void_p(), None
    try:
        bitmap = _gdi.CreateDIBSection(dc, byref(_core_header(width, height)), 0, byref(bits), None, 0)
        if not bitmap:
            raise OSError("cannot create bitmap")
        if not _gdi.SelectObject(dc, bitmap):
            raise OSError("cannot select bitmap")
        area = _Rect(0, 0, width, height)
        _user.FillRect(dc, byref(area), _gdi.GetStockObject(0))  # white
        _gdi.EnumEnhMetaFile(dc, meta, _play_record, None, byref(area))
        _gdi.GdiFlush()
        return ctypes.string_at(bits, height * ((width * 3 + 3) & -4))
    finally:
        _gdi.DeleteEnhMetaFile(meta)
        if bitmap:
            _gdi.DeleteObject(bitmap)
        _gdi.DeleteDC(dc)


def install(cls, module) -> None:
    module.display, module.display_mode = ImagingDisplay, display_mode
    module.grabscreen_win32, module.grabclipboard_win32 = grabscreen_win32, grabclipboard_win32
    module.createwindow, module.eventloop, module.drawwmf = createwindow, eventloop, drawwmf
