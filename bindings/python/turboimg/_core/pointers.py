"""Addresses of Python buffers, without copying them."""
from __future__ import annotations

import ctypes
from ctypes import c_char_p, c_int, c_ssize_t, c_void_p, py_object

from .native import connector


class PyBufferStruct(ctypes.Structure):
    _fields_ = [
        ("buf", c_void_p), ("obj", c_void_p), ("len", c_ssize_t), ("itemsize", c_ssize_t), ("readonly", c_int),
        ("ndim", c_int), ("format", c_char_p), ("shape", c_void_p), ("strides", c_void_p), ("suboffsets", c_void_p),
        ("internal", c_void_p),
    ]


_get = ctypes.pythonapi.PyObject_GetBuffer
_get.restype, _get.argtypes = c_int, (py_object, c_void_p, c_int)
_release = ctypes.pythonapi.PyBuffer_Release
_release.restype, _release.argtypes = None, (c_void_p,)

_new_bytes = ctypes.pythonapi.PyBytes_FromStringAndSize
_new_bytes.restype, _new_bytes.argtypes = py_object, (c_void_p, c_ssize_t)
# A bytes object's data starts right after its header, whose size never changes.
_BYTES_DATA = bytes.__basicsize__ - 1


class Pinned:
    """Holds a buffer open: `ptr` stays valid until this object goes away."""

    __slots__ = ("ptr", "nbytes", "readonly", "_view")

    def __init__(self, obj):
        if connector is not None:
            try:
                self._view = view = memoryview(obj)
                self.ptr, self.nbytes = connector.look(view)
                self.readonly = view.readonly
                return
            except (BufferError, TypeError, ValueError):
                pass  # ask again below, for the error callers expect
        self._view = None
        view = PyBufferStruct()
        _get(obj, ctypes.addressof(view), 0)  # raises when `obj` has no contiguous buffer
        self._view = view
        self.ptr, self.nbytes, self.readonly = view.buf or 0, view.len, bool(view.readonly)

    def __del__(self):
        if self._view.__class__ is PyBufferStruct:
            _release(ctypes.addressof(self._view))


def raw_bytes(n: int) -> tuple[bytes, int]:
    """A new bytes object with undefined contents, and its address. Fill it before anyone sees it."""
    if n <= 1:  # these come from a shared cache
        data = bytes(bytearray(n))
        return data, id(data) + _BYTES_DATA
    data = _new_bytes(None, n)
    return data, id(data) + _BYTES_DATA
