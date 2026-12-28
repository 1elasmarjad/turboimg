"""Loads the Blood library and gives each export its ctypes signature."""
from __future__ import annotations

import ctypes
import os
import sys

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


lib = _Lib()
for _name, (_ret, _args) in FUNCS.items():
    _f = getattr(_dll, _name)
    _f.restype, _f.argtypes = _ret, _args
    setattr(lib, _name, _f)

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
