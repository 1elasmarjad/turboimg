"""CPython's own argument parser, for the cases a fast path gives up on.

A fast path accepts only arguments it is sure about. Everything else, wrong arguments included, goes
through `PyArg_ParseTuple` exactly as in Pillow's C, so the errors carry the same type and text.
"""
from __future__ import annotations

import ctypes

_SLOT = {"s": ctypes.c_char_p, "i": ctypes.c_int, "f": ctypes.c_float, "d": ctypes.c_double, "L": ctypes.c_longlong, "O": ctypes.py_object}
_parse = ctypes.pythonapi["PyArg_ParseTuple"]
_parse.restype = ctypes.c_int
_parse.argtypes = None
_is_number = ctypes.pythonapi["PyNumber_Check"]
_is_number.argtypes = (ctypes.py_object,)
_is_sequence = ctypes.pythonapi["PySequence_Check"]
_is_sequence.argtypes = (ctypes.py_object,)


def parse(args: tuple, fmt: str, *defaults) -> list:
    """`PyArg_ParseTuple(args, fmt, ...)`. `defaults` fill the optional slots, which come last."""
    kinds = [_SLOT[c] for c in fmt.split(":")[0] if c in _SLOT]
    slots = [k() for k in kinds]
    for slot, value in zip(reversed(slots), reversed(defaults)):
        slot.value = value
    if not _parse(ctypes.py_object(args), fmt.encode(), *map(ctypes.byref, slots)):
        raise SystemError("PyArg_ParseTuple failed without an error")
    return [s.value if v is not ctypes.py_object else None for s, v in zip(slots, kinds)]


def is_number(x) -> bool:
    return bool(_is_number(x))


def is_sequence(x) -> bool:
    return bool(_is_sequence(x))
