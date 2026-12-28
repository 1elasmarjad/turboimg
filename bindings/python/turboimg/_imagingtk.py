"""Replaces Pillow's `_imagingtk`: the two Tcl commands ImageTk uses to move pixels in and out of Tk.

Both work on Tk's own functions, found in the libraries that tkinter has already loaded.
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import CFUNCTYPE, POINTER, Structure, byref, c_char_p, c_int, c_void_p

from ._core.cstruct import MODE_IDS, ImageStruct

_OK, _ERROR, _REPLACE = 0, 1, 1
_MAGIC = b"Pillow Imaging"
_EXPECTED = b'capsule object "Pillow Imaging" at 0x'


class _Block(Structure):
    _fields_ = [("pixels", c_void_p), ("width", c_int), ("height", c_int), ("pitch", c_int), ("pixelsize", c_int), ("offset", c_int * 4)]


_Command = CFUNCTYPE(c_int, c_void_p, c_void_p, c_int, POINTER(c_char_p))
_NEEDS = {
    "Tcl_CreateCommand": (c_void_p, (c_void_p, c_char_p, _Command, c_void_p, c_void_p)),
    "Tcl_AppendResult": (None, (c_void_p, c_char_p, c_void_p)),
    "Tk_FindPhoto": (c_void_p, (c_void_p, c_char_p)),
    "Tk_PhotoGetImage": (c_int, (c_void_p, POINTER(_Block))),
    "Tk_PhotoPutBlock": (c_int, (c_void_p, c_void_p, POINTER(_Block), c_int, c_int, c_int, c_int, c_int)),
}
_tk: dict = {}


def _libraries():
    import _tkinter

    if sys.platform != "win32":
        yield ctypes.PyDLL(None)
        yield ctypes.PyDLL(_tkinter.__file__)
        return
    kernel = ctypes.WinDLL("kernel32")
    kernel.GetCurrentProcess.restype = c_void_p
    kernel.K32EnumProcessModules.argtypes = c_void_p, c_void_p, c_int, c_void_p
    handles, used = (c_void_p * 4096)(), c_int()
    kernel.K32EnumProcessModules(kernel.GetCurrentProcess(), handles, ctypes.sizeof(handles), byref(used))
    for h in handles[: min(used.value, ctypes.sizeof(handles)) // ctypes.sizeof(c_void_p)]:
        yield ctypes.PyDLL("tk", handle=h)


def _load() -> None:
    for library in _libraries():
        for name in _NEEDS.keys() - _tk.keys():
            f = getattr(library, name, None)
            if f is not None:
                f.restype, f.argtypes = _NEEDS[name]
                _tk[name] = f
        if len(_tk) == len(_NEEDS):
            return
    raise RuntimeError("Could not find Tcl routines")


def _image(name: bytes) -> ImageStruct | None:
    """The struct behind a capsule's `repr`, which is how it travels through Tcl."""
    text = name[1:] if name.startswith(b"<") else name
    if not text.startswith(_EXPECTED):
        return None
    address = int(text[len(_EXPECTED):].split(b">")[0], 16)
    if name.startswith(b"<"):
        capsule = ctypes.cast(address, ctypes.py_object)
        api = ctypes.pythonapi
        api.PyCapsule_IsValid.argtypes = ctypes.py_object, c_char_p
        if not api.PyCapsule_IsValid(capsule, _MAGIC):
            return None
        api.PyCapsule_GetPointer.restype = c_void_p
        api.PyCapsule_GetPointer.argtypes = ctypes.py_object, c_char_p
        address = api.PyCapsule_GetPointer(capsule, _MAGIC)
    return ImageStruct.from_address(address)


def _command(usage: bytes, missing: bytes):
    """Checks a command's arguments, then calls the function with the photo and the image."""

    def wrap(work):
        def run(_data, interp, argc, argv):
            def fail(*words: bytes) -> int:
                _tk["Tcl_AppendResult"](interp, b"".join(words), None)
                return _ERROR

            try:
                if argc != 3:
                    return fail(b"usage: ", argv[0], usage)
                photo = _tk["Tk_FindPhoto"](interp, argv[1])
                if not photo:
                    return fail(missing)
                im = _image(argv[2])
                if im is None:
                    return fail(b"bad name")
                problem = work(interp, photo, im)
                return fail(problem) if problem else _OK
            except Exception as e:  # noqa: BLE001 - an exception can't cross Tcl
                return fail(str(e).encode())

        return _Command(run)

    return wrap


@_command(b" destPhoto srcImage", b"destination photo must exist")
def _put(interp, photo, im):
    if not im.block:
        return b"bad display memory"
    if im.mode in (MODE_IDS["1"], MODE_IDS["L"]):
        size, offsets = 1, (0, 0, 0, 0)
    elif im.mode in (MODE_IDS["RGB"], MODE_IDS["RGBA"], MODE_IDS["RGBX"], MODE_IDS["RGBa"]):
        size, offsets = 4, (0, 1, 2, 3 if im.mode == MODE_IDS["RGBA"] else 0)  # 0: no alpha
    else:
        return b"Bad mode"
    block = _Block(im.block, im.xsize, im.ysize, im.linesize, size, offsets)
    _tk["Tk_PhotoPutBlock"](interp, photo, byref(block), 0, 0, im.xsize, im.ysize, _REPLACE)
    return None


@_command(b" srcPhoto destImage", b"source photo must exist")
def _get(_interp, photo, im):
    block = _Block()
    _tk["Tk_PhotoGetImage"](photo, byref(block))
    if not im.image32 or block.height > im.ysize or block.pitch > im.linesize:
        return b"image doesn't fit"
    rows = (c_void_p * block.height).from_address(im.image)
    for y, row in enumerate(rows):
        ctypes.memmove(row, block.pixels + y * block.pitch, block.pitch)
    return None


def tkinit(interp: int, /) -> None:
    """Adds `PyImagingPhoto` and `PyImagingPhotoGet` to a Tcl interpreter, given its address."""
    if len(_tk) != len(_NEEDS):
        _load()
    _tk["Tcl_CreateCommand"](interp, b"PyImagingPhoto", _put, None, None)
    _tk["Tcl_CreateCommand"](interp, b"PyImagingPhotoGet", _get, None, None)
