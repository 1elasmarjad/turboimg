"""Loads the Blood library and gives each export its ctypes signature."""
from __future__ import annotations

import ctypes
import os
import sys
from operator import index

from .._abi import FUNCS

_NAMES = {"win32": "turboimg.dll", "darwin": "libturboimg.dylib"}
_PATH = os.environ.get("TURBOIMG_LIB") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    _NAMES.get(sys.platform, "libturboimg.so"),
)
_dll = ctypes.CDLL(_PATH)

OK, TRAP, BAD_ARG, BAD_MODE, MALFORMED, UNSUPPORTED, TOO_SMALL, TRUNCATED = 1, 0, -1, -2, -3, -4, -5, -6
_MESSAGES = {
    BAD_ARG: "bad argument to the image engine",
    BAD_MODE: "image has wrong mode",
    MALFORMED: "broken data stream",
    UNSUPPORTED: "unsupported operation",
    TOO_SMALL: "buffer is not large enough",
    TRUNCATED: "image file is truncated",
}


class _Lib:
    """`lib.ti_name(...)`, with argument types from the generated table."""


try:
    # Free-threaded Pythons lay objects out differently, and Windows would load the file anyway.
    if os.environ.get("TURBOIMG_CONNECTOR") == "0" or "free-threading" in sys.version:
        raise ImportError
    from .. import _connector as connector
except ImportError:  # not built, or a Python without the stable ABI: ctypes does everything
    connector = None


def _address(x) -> int:
    """What ctypes would pass for `x`, for the arguments the connector doesn't know."""
    try:
        return index(x)
    except TypeError:
        return ctypes.cast(x, ctypes.c_void_p).value or 0


if connector is not None:
    connector.setup(type(ctypes.c_char * 1), type(ctypes.byref(ctypes.c_int())), _address)

_WIDE = (ctypes.c_uint64, ctypes.c_size_t, ctypes.c_void_p)


def address(name: str) -> int:
    """Where an export starts, for code that calls it without ctypes."""
    return ctypes.cast(getattr(_dll, name), ctypes.c_void_p).value


def _bind(name: str, release: bool = True):
    """The export through the connector if it can take it, else through ctypes."""
    ret, args = FUNCS[name]
    kinds = "".join({ctypes.c_float: "f", ctypes.c_double: "d"}.get(a, "i") for a in args)
    floats = len(kinds) - kinds.count("i")
    f = getattr(_dll, name)
    if connector is not None and len(args) <= 24 and floats <= 8 and ret not in (ctypes.c_float, ctypes.c_double):
        return connector.bind(address(name), kinds, ret in _WIDE, release)
    if not release:
        f = getattr(ctypes.PyDLL(_PATH, handle=_dll._handle), name)
    f.restype, f.argtypes = ret, args
    return f


lib = _Lib()
for _name in FUNCS:
    setattr(lib, _name, _bind(_name))


def quick(name: str):
    """`lib.name` for calls of a microsecond or so: it keeps the GIL, which also keeps two threads
    from drawing on one image at once. Its pointer and length arguments must be ready-made by
    `as_pointer` and `as_size`."""
    if connector is not None:
        return _bind(name, release=False)
    f = getattr(ctypes.PyDLL(_PATH, handle=_dll._handle), name)
    f.restype = ctypes.c_int
    return f


# ctypes passes `from_param` results on as they are; converting on every call costs more.
as_pointer = int if connector is not None else ctypes.c_void_p.from_param
as_size = int if connector is not None else ctypes.c_size_t.from_param

for _name in ("blood_last_trap_code", "blood_last_trap_msg"):
    try:
        _f = getattr(_dll, _name)
        _f.argtypes = ()
        _f.restype = ctypes.c_char_p if _name.endswith("msg") else ctypes.c_uint32
        setattr(lib, _name, _f)
    except AttributeError:
        pass


def check(status: int) -> int:
    """Raises for anything but success. An export returns 0 only when it trapped."""
    if status >= 1:
        return status
    if status == TRAP:
        code = lib.blood_last_trap_code() if hasattr(lib, "blood_last_trap_code") else "?"
        raise RuntimeError(f"turboimg engine trap (code {code})")
    if status == BAD_MODE:
        raise ValueError(_MESSAGES[status])
    raise (OSError if status in (MALFORMED, TRUNCATED) else ValueError)(_MESSAGES.get(status, f"engine error {status}"))
