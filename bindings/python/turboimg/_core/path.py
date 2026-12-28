"""`core.path` and `core.outline`, and the coordinate parser every drawing call shares."""
from __future__ import annotations

import ctypes
import math
import operator
from array import array
from itertools import chain
from marshal import dumps
from struct import error as struct_error, iter_unpack, pack

from .cargs import is_number, is_sequence, parse
from .native import check, connector, lib

_f32 = ctypes.c_float


def _number(op) -> float:
    """What `assign_item_to_array` stores for one number. Ints lose precision to `float` first."""
    if isinstance(op, float):
        return op.__float__()
    if isinstance(op, int):
        if not -(2**63) <= op < 2**63:
            raise OverflowError("Python int too large to convert to C long")
        return _f32(int(op)).value
    return parse((op,), "d")[0]


class _Coordinates:
    """`PyPath_Flatten`, item by item. `pending` is an error C would leave set and carry on from."""

    def __init__(self, data):
        self.xy = array("d")
        self.pending = None
        for op in self._items(data):
            self._add(op)
        if len(self.xy) & 1:
            raise ValueError("wrong number of coordinates")

    @staticmethod
    def _items(data):
        if isinstance(data, (list, tuple)):
            return list(data)
        if not is_sequence(data):
            raise TypeError("argument must be sequence")
        items = []
        for i in range(len(data)):
            try:
                items.append(data[i])
            except IndexError:
                break
        return items

    def _put(self, op) -> None:
        try:
            self.xy.append(_number(op))
        except Exception as e:  # noqa: BLE001
            self.pending = e
            self.xy.append(-1.0)

    def _add(self, op) -> None:
        if isinstance(op, (float, int)) or is_number(op):
            self._put(op)
        elif isinstance(op, list):
            if len(op) != 2:
                raise ValueError("coordinate list must contain exactly 2 coordinates")
            for v in op:
                if not is_number(v):
                    raise ValueError("coordinate list must contain numbers")
                self._put(v)
        else:
            if not isinstance(op, tuple):
                raise ValueError("incorrect coordinate type")
            try:
                self.xy.extend(parse(op, "dd"))
            except Exception:  # noqa: BLE001
                raise ValueError("incorrect coordinate type") from None


def failed(pending: Exception) -> SystemError:
    """What Python makes of a C call that finished although a coordinate had failed in it."""
    e = SystemError("the call returned a result with an exception set")
    e.__cause__ = pending
    return e


def packed(data) -> bytes | None:
    """A list or tuple of (x, y) tuples, or of floats, as doubles. None if it isn't quite that. It
    takes the numbers `marshal` doesn't know, such as numpy's; for others `marshal` is quicker."""
    types = set(map(type, data))
    n = len(data)
    if types == {tuple}:
        if set(map(len, data)) != {2}:
            return None
        n, data = 2 * n, chain.from_iterable(data)
    elif types != {float} or n & 1:
        return None
    try:
        return pack(f"{n}d", *data)
    except (struct_error, TypeError, OverflowError):
        return None


def flatten(data) -> tuple[array, Exception | None]:
    """Any coordinate argument as x, y doubles, with Pillow's rules, quirks and errors. The second
    value is an error C goes on from, with -1 for the number: raise `failed(it)` when done."""
    if type(data) is list or type(data) is tuple:
        raw = connector.coords(data) if connector is not None else None
        if raw is not None:
            return array("d", raw), None
        try:
            raw = dumps(data, 2)
        except ValueError:
            pass
        else:
            xy = array("d", bytes(min(len(raw) // 5, 2 * len(data)) * 8))
            count = ctypes.c_uint64()
            if lib.ti_path_read(raw, len(raw), _address(xy), len(xy), ctypes.addressof(count), 1) == 1:
                del xy[count.value :]
                return xy, None
        raw = packed(data)
        if raw is not None:
            return array("d", raw), None
    if isinstance(data, Path):
        return data._xy[:], None
    try:
        view = memoryview(data)
    except (TypeError, BufferError):
        pass
    else:  # a buffer is taken to hold C floats, whatever it says
        if not view.c_contiguous:
            raise ValueError("ndarray is not C-contiguous")
        raw = bytes(view)
        return array("d", array("f", raw[: len(raw) // 8 * 8])), None
    c = _Coordinates(data)
    return c.xy, c.pending


def _address(a: array) -> int:
    return a.buffer_info()[0]


class Path:
    """A list of points, kept as packed doubles so that the engine can work on it in place."""

    __slots__ = ("_xy", "_mapping")

    def __init__(self, data, /):
        self._mapping = False
        if isinstance(data, int):
            count = operator.index(data)
            if not -(2**63) <= count < 2**63:
                raise OverflowError("Python int too large to convert to C ssize_t")
            if count < 0 or count > 2**60 - 2:
                raise MemoryError
            self._xy = array("d", bytes(16)) * count
        else:
            self._xy, pending = flatten(data)
            if pending is not None:
                raise failed(pending)

    def __len__(self) -> int:
        return len(self._xy) // 2

    def __getitem__(self, item):
        xy = self._xy
        try:
            i = operator.index(item)
        except TypeError:
            if not isinstance(item, slice):
                if hasattr(type(item), "__index__"):
                    raise
                raise TypeError(f"Path indices must be integers, not {type(item).__name__}") from None
        else:
            if not -(2**63) <= i < 2**63:
                raise IndexError(f"cannot fit '{type(item).__name__}' into an index-sized integer")
            n = len(xy) // 2
            if i < 0:
                i += n
            if i < 0 or i >= n:
                raise IndexError("path index out of range")
            return xy[2 * i], xy[2 * i + 1]
        start, stop, step = item.indices(len(xy) // 2)
        if len(range(start, stop, step)) == 0:
            return Path(0)
        if step != 1:
            raise TypeError("slice steps not supported")
        new = Path(0)
        new._xy = xy[2 * start : 2 * stop]
        return new

    def _target(self, i) -> int:
        """The index an assignment means."""
        if not hasattr(type(i), "__index__"):
            raise TypeError(f"sequence index must be integer, not '{type(i).__name__}'")
        kind, i = type(i).__name__, operator.index(i)
        if not -(2**63) <= i < 2**63:
            raise IndexError(f"cannot fit '{kind}' into an index-sized integer")
        n = len(self._xy) // 2
        if not -n <= i < n:
            raise IndexError("path assignment index out of range")
        return i % n

    def __setitem__(self, i, op) -> None:
        i = self._target(i)
        self._xy[2 * i], self._xy[2 * i + 1] = parse(op, "dd")

    def __delitem__(self, i) -> None:
        self._target(i)
        raise TypeError("cannot delete from path")

    @property
    def id(self) -> int:
        return _address(self._xy)

    def getbbox(self) -> tuple[float, float, float, float]:
        xy = self._xy
        n = len(xy)
        if n == 0:
            return 0.0, 0.0, 0.0, 0.0
        if n <= 64:
            xs, ys = xy[0::2], xy[1::2]
            box = min(xs), min(ys), max(xs), max(ys)
            if box[0] == box[0] and box[1] == box[1]:
                return box
        out = (ctypes.c_double * 4)()
        check(lib.ti_path_bbox(_address(xy), n, ctypes.addressof(out), 4))
        return tuple(out)

    def tolist(self, *args) -> list:
        flat = args[0] if len(args) == 1 and type(args[0]) is bool else parse(args, "|i:tolist", 0)[0]
        return self._xy.tolist() if flat else list(iter_unpack("2d", self._xy))

    def compact(self, *args) -> int:
        if self._mapping:
            raise ValueError("Path compacted during mapping")
        xy = self._xy
        n = len(xy)
        if n == 0:
            return 0
        limit = parse(args, "|d:compact", 2.0)[0] if args else 2.0
        kept = ctypes.c_uint64()
        check(lib.ti_path_compact(_address(xy), n, limit, ctypes.addressof(kept), 1))
        del xy[2 * kept.value :]
        return n // 2 - kept.value

    def map(self, function, /) -> None:
        xy = self._xy
        self._mapping = True
        try:
            for i in range(0, len(xy), 2):
                p = function(xy[i], xy[i + 1])
                if type(p) is tuple and len(p) == 2 and type(p[0]) is float is type(p[1]):
                    xy[i], xy[i + 1] = p
                elif isinstance(p, tuple):
                    xy[i], xy[i + 1] = parse(p, "dd")
                else:
                    raise SystemError("new style getargs format but argument is not a tuple")
        finally:
            self._mapping = False

    def transform(self, *args) -> None:
        *m, wrap = parse(args, "(dddddd)|d:transform", 0.0)
        xy = self._xy
        if not xy:
            return
        matrix = array("d", m)
        check(lib.ti_path_transform(_address(xy), len(xy), _address(matrix), 6))
        if wrap != 0.0:
            for i in range(0, len(xy), 2):
                xy[i] = _fmod(xy[i], wrap)


def _fmod(x: float, y: float) -> float:
    try:
        return math.fmod(x, y)
    except ValueError:  # C answers NaN
        return math.nan


def _c_int(v: float) -> int:
    return int(v) if -2147483649.0 < v < 2147483648.0 else -(2**31)


class Outline:
    """A list of edges, four ints each. Positions are C floats, so they are rounded as they come."""

    __slots__ = ("sides", "_at", "_from")

    def __init__(self):
        self.sides = array("i")
        self._at = self._from = (0.0, 0.0)

    def move(self, *args) -> None:
        x, y = parse(args, "ff")
        self._at = self._from = (x, y)

    def _to(self, x: float, y: float) -> None:
        a, b = self._at
        self.sides.extend((_c_int(a), _c_int(b), _c_int(x), _c_int(y)))
        self._at = (x, y)

    def line(self, *args) -> None:
        self._to(*parse(args, "ff"))

    def curve(self, *args) -> None:
        points = array("f", (*self._at, *parse(args, "ffffff")))
        sides, end = (ctypes.c_int32 * 128)(), (ctypes.c_float * 2)()
        check(lib.ti_outline_curve(_address(points), 8, ctypes.addressof(sides), 128, ctypes.addressof(end), 2))
        self.sides.frombytes(bytes(sides))
        self._at = tuple(end)

    def close(self) -> None:
        if self._at != self._from:
            self._to(*self._from)

    def transform(self, *args) -> None:
        # Pillow transforms the edges into a buffer it then frees, so what is left is no edges.
        parse(args, "(dddddd)")
        if not self.sides:  # and it takes an empty buffer for a failed allocation
            raise failed(MemoryError())
        del self.sides[:]


def outline() -> Outline:
    return Outline()


def install(cls, module) -> None:
    module.path = Path
    module.outline = outline
