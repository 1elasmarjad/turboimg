"""Images over memory someone else owns: `map_buffer` (numpy arrays, mmaps) and the Arrow C data
interface, both ways."""
from __future__ import annotations

import ctypes
from ctypes import c_char_p, c_int64, c_void_p, py_object
from functools import cache
from operator import index

from . import storage
from .buffers import Buffer, Lease
from .image import FLOAT32, I16, INT32, MODES, ImagingCore
from .native import check, connector, lib
from .pointers import Pinned

_MAX = 2**63 - 1


def map_buffer(target, size, codec: str, offset: int, args) -> ImagingCore:
    """An image that shows `target`'s memory. Rows with padding, or stored bottom-up, are copied:
    turboimg images are always tightly packed."""
    w, h = index(size[0]), index(size[1])
    mode, stride, ystep = args
    offset, stride, ystep = index(offset), index(stride), index(ystep)
    px = 1 if mode in ("L", "P") else 2 if mode.startswith("I;16") else 4
    try:
        pin = Pinned(target)
    except TypeError:
        raise TypeError("expected string or buffer") from None
    row = w * px
    stride = max(stride, row)
    if stride > 0 and h > _MAX // stride:
        raise MemoryError("Integer overflow in ysize")
    if offset > _MAX - h * stride:
        raise MemoryError("Integer overflow in offset")
    if offset + h * stride > pin.nbytes:
        raise ValueError("buffer is not large enough")
    if mode not in MODES:
        raise ValueError("unrecognized image mode")
    n = row * h
    if n and MODES[mode][2] == px and stride == row and (ystep > 0 or h == 1):
        buf = Buffer.borrowed(pin.ptr + offset, n, pin)
        if not pin.readonly:
            buf.shares = 1  # writing goes through to the caller's memory, as with Pillow
        im = ImagingCore(mode, (w, h), buf=buf)
    else:
        im = ImagingCore(mode, (w, h), zero=MODES[mode][2] != px)
        if n and MODES[mode][2] == px:
            check(lib.ti_unpack(
                {1: 24, 2: 25, 4: 26}[px], pin.ptr + offset, h * stride, stride, im.buf.ptr, n, row, w, h, ystep <= 0))
        im.layout = storage.TIGHT if h <= 1 else storage.LOOSE
    im.readonly = int(pin.readonly)
    return im


# -- Arrow -------------------------------------------------------------------


class ArrowSchema(ctypes.Structure):
    pass


ArrowSchema._fields_ = [
    ("format", c_char_p), ("name", c_char_p), ("metadata", c_void_p), ("flags", c_int64), ("n_children", c_int64),
    ("children", ctypes.POINTER(ctypes.POINTER(ArrowSchema))), ("dictionary", c_void_p), ("release", c_void_p),
    ("private_data", c_void_p),
]


class ArrowArray(ctypes.Structure):
    pass


ArrowArray._fields_ = [
    ("length", c_int64), ("null_count", c_int64), ("offset", c_int64), ("n_buffers", c_int64), ("n_children", c_int64),
    ("buffers", ctypes.POINTER(c_void_p)), ("children", ctypes.POINTER(ctypes.POINTER(ArrowArray))),
    ("dictionary", c_void_p), ("release", c_void_p), ("private_data", c_void_p),
]

_Release = ctypes.CFUNCTYPE(None, c_void_p)
_Destructor = ctypes.PYFUNCTYPE(None, c_void_p)
_new_capsule = ctypes.PYFUNCTYPE(py_object, c_void_p, c_char_p, c_void_p)(("PyCapsule_New", ctypes.pythonapi))
_pointer = ctypes.PYFUNCTYPE(c_void_p, py_object, c_char_p)(("PyCapsule_GetPointer", ctypes.pythonapi))
_raw_pointer = ctypes.PYFUNCTYPE(c_void_p, c_void_p, c_char_p)(("PyCapsule_GetPointer", ctypes.pythonapi))
_SCHEMA, _ARRAY = b"arrow_schema", b"arrow_array"

# A consumer may move a struct elsewhere before releasing it, so what a struct needs is kept under
# a number stored in `private_data`. The structs themselves stay with their capsule.
_held: dict[int, tuple] = {}
_structs: dict[int, object] = {}
_next = 0


def _hold(*things) -> int:
    global _next
    _next += 1
    _held[_next] = things
    return _next


def _release_struct(kind):
    @_Release
    def release(address):
        s = kind.from_address(address)
        for i in range(s.n_children):
            child = s.children[i].contents
            if child.release:
                _Release(child.release)(ctypes.addressof(child))
        key, s.release = s.private_data, None
        _held.pop(key, None)

    return release


_release_schema, _release_array = _release_struct(ArrowSchema), _release_struct(ArrowArray)


def _destroy(kind, name):
    @_Destructor
    def destroy(capsule):
        address = _raw_pointer(capsule, name)
        s = kind.from_address(address)
        if s.release:
            _Release(s.release)(address)
        _structs.pop(address, None)

    return destroy


_destroy_schema, _destroy_array = _destroy(ArrowSchema, _SCHEMA), _destroy(ArrowArray, _ARRAY)


def _capsule(s, name, destructor):
    address = ctypes.addressof(s)
    _structs[address] = s
    return _new_capsule(address, name, ctypes.cast(destructor, c_void_p))


_BANDS = {
    "I;16": "I", "I;16L": "I", "I;16B": "I", "I;16N": "I", "LA": "LXXA", "La": "LXXa", "PA": "PXXA", "RGB": "RGBX",
    "YCbCr": ("Y", "Cb", "Cr", "X"), "LAB": "LabX", "HSV": "HSVX",
}


_FORMATS = {INT32: b"i", FLOAT32: b"f", I16: b"s"}


def _format(im) -> bytes:
    return _FORMATS.get(im.type, b"C")


def _check_layout(im) -> None:
    if not storage.contiguous(im):
        raise ValueError("Image rows are not contiguous in memory.")


@cache
def _metadata(bands) -> bytes:
    """Arrow's form of {"image": {"bands": [...]}}."""
    names = ", ".join(f'"{b}"' for b in bands)
    value = f'{{"bands": [{names}]}}'.encode()
    size = [n.to_bytes(4, "little") for n in (1, 5, len(value))]
    return size[0] + size[1] + b"image" + size[2] + value


def _schema(fmt: bytes, name: bytes, bands=None, child=None) -> ArrowSchema:
    s = ArrowSchema(format=fmt, name=name)
    text = children = None
    if bands:
        text = ctypes.create_string_buffer(_metadata(bands))
        s.metadata = ctypes.addressof(text)
    if child is not None:
        children = (ctypes.POINTER(ArrowSchema) * 1)(ctypes.pointer(child))
        s.n_children, s.children = 1, children
    s.private_data = _hold(fmt, name, text, children, child)
    s.release = ctypes.cast(_release_schema, c_void_p)
    return s


def arrow_c_schema(self):
    _check_layout(self)
    bands = _BANDS.get(self.mode, self.mode)
    if connector is not None:
        if self.bands == 1:
            return connector.arrow_schema(_format(self), bands[0].encode(), _metadata(bands[:1]), False)
        return connector.arrow_schema(b"C", self.mode.encode(), _metadata(bands), True)
    if self.bands == 1:
        s = _schema(_format(self), bands[0].encode(), bands[:1])
    else:
        s = _schema(b"+w:4", b"", child=_schema(b"C", self.mode.encode(), bands))
    return _capsule(s, _SCHEMA, _destroy_schema)


def _array(length: int, buffers, keep, child=None) -> ArrowArray:
    table = (c_void_p * len(buffers))(*buffers)
    a = ArrowArray(length=length, n_buffers=len(buffers), buffers=table)
    children = None
    if child is not None:
        children = (ctypes.POINTER(ArrowArray) * 1)(ctypes.pointer(child))
        a.n_children, a.children = 1, children
    a.private_data = _hold(table, keep, children, child)
    a.release = ctypes.cast(_release_array, c_void_p)
    return a


def arrow_c_array(self, requested_schema=None):
    """The pixels themselves, not a copy. A later write to the image leaves them as they are."""
    _check_layout(self)
    n = self.xsize * self.ysize
    if self.buf.stable:
        ptr, keep = self.buf.ptr, Lease(self.buf)
    else:
        ptr, keep = self.buf.ptr, self.buf
    if connector is not None:
        return connector.arrow_array(ptr, n, self.bands > 1, keep)
    if self.bands == 1:
        a = _array(n, [None, ptr if n else None], keep)
    else:
        a = _array(n, [None], keep, child=_array(n * 4, [None, ptr if n else None], keep))
    return _capsule(a, _ARRAY, _destroy_array)


def _look(schema_capsule, array_capsule):
    """What `new_arrow` needs to know. `connector.arrow_look` is the same in C."""
    schema = ArrowSchema.from_address(_pointer(schema_capsule, _SCHEMA))
    outer = ArrowArray.from_address(_pointer(array_capsule, _ARRAY))
    first = schema.children[0].contents.format if schema.n_children > 0 and schema.children else None
    child = outer.children[0].contents if outer.n_children == 1 and outer.children else None
    a = child or outer
    return (schema.format, first, schema.n_children, outer.length, outer.n_children, child.length if child else -1,
            a.n_buffers, (a.buffers[1] or 0) if a.n_buffers == 2 else 0, a.offset)


def new_arrow(mode: str, size, schema_capsule, array_capsule) -> ImagingCore:
    look = _look if connector is None else connector.arrow_look
    fmt, first, nested, length, arrays, inner, buffers, data, offset = look(schema_capsule, array_capsule)
    w, h = index(size[0]), index(size[1])
    if w < 0 or h < 0:
        raise ValueError("bad image size")
    if mode not in MODES:
        raise ValueError("unrecognized image mode")
    kind, bands, px = MODES[mode]
    own, n = _FORMATS.get(kind, b"C"), w * h
    if ((fmt == b"I" and px == 4 and bands >= 2) or (fmt == own and bands == 1)) and n == length:
        width = px
    elif (fmt == b"+w:4" and px == 4 and first == b"C" and own == b"C" and n == length and arrays == 1 and inner == 4 * n) or (
            fmt == b"C" and px == 4 and nested == 0 and own == b"C" and length == 4 * n):
        width = 1
    else:
        ImagingCore(mode, (w, h), zero=False)  # an impossible size is the first complaint
        raise ValueError("Invalid Arrow array mode or size mismatch")
    if not data:
        raise ValueError("Arrow Array, exactly 2 buffers required")
    im = ImagingCore(mode, (w, h), buf=Buffer.borrowed(data + width * offset, n * px, array_capsule))
    im.readonly = 1
    im.layout = storage.TIGHT
    return im


def install(cls, module) -> None:
    cls.__arrow_c_schema__, cls.__arrow_c_array__ = arrow_c_schema, arrow_c_array
    module.map_buffer, module.new_arrow = map_buffer, new_arrow
