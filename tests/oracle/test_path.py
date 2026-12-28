"""`core.path` and `core.outline` against Pillow's."""
from __future__ import annotations

import operator
import random
from array import array

import numpy as np
import PIL.Image as RealImage
import PIL.ImagePath as RealPath
import pytest
import turboimg.Image as OurImage
import turboimg.ImagePath as OurPath
from test_draw import BAD_XY, Num, outcome


def points(r, n):
    return [(r.uniform(-99, 99), r.uniform(-99, 99)) for _ in range(n)]


def bits(p):
    return [v.hex() for pt in p for v in pt] if not isinstance(p, tuple) else p


def test_constructor():
    for xy in (*BAD_XY, 0, 3, -1, 2**62, 2**70, True):
        if hasattr(xy, "send"):
            continue
        a, b = outcome(RealPath.Path, xy), outcome(OurPath.Path, xy)
        assert bits(a) == bits(b), xy
    for args in ((), (1, 2)):
        assert outcome(RealImage.core.path, *args) == outcome(OurImage.core.path, *args)


@pytest.mark.parametrize("n", (1, 2, 3, 31, 33, 500))
def test_methods(n):
    r = random.Random(n)
    for _ in range(20):
        pts = points(r, n)
        a, b = RealPath.Path(pts), OurPath.Path(pts)
        assert a.getbbox() == b.getbbox()
        m = tuple(r.choice((0, 1, r.uniform(-3, 3))) for _ in range(6))
        wrap = r.choice((None, 0.0, 7.5, -3))
        for p in (a, b):
            p.transform(m) if wrap is None else p.transform(m, wrap)
        assert bits(a) == bits(b), (m, wrap)
        limit = r.choice((None, 1.0, 50.0, 0, -1))
        assert (a.compact() if limit is None else a.compact(limit)) == (b.compact() if limit is None else b.compact(limit))
        assert bits(a) == bits(b)
        for p in (a, b):
            p.map(lambda x, y: (x * 2, y - 1))
        assert a.tolist() == b.tolist()
        assert a.tolist(1) == b.tolist(1) == a.tolist(True) == b.tolist(True)


def test_special_values():
    inf, nan = float("inf"), float("nan")
    for xy in ([nan, 1, 2, 3], [1, 2, nan, 3], [inf, 1, -inf, 2], [1, nan, 2, 3] * 40, []):
        a, b = RealPath.Path(xy), OurPath.Path(xy)
        assert repr(a.getbbox()) == repr(b.getbbox()), xy
        for m in ((1, 0, 0, 0, 1, 0), (0, 0, 3, 0, 0, 4), (1, 2, 3, 4, 5, 6)):
            for args in ((m,), (m, 5.0)):
                pa, pb = RealPath.Path(a), OurPath.Path(b)
                pa.transform(*args)
                pb.transform(*args)
                assert repr(list(pa)) == repr(list(pb))
        assert a.compact(1.0) == b.compact(1.0)


def test_items():
    pts = points(random.Random(1), 6)
    a, b = RealPath.Path(pts), OurPath.Path(pts)
    keys = (0, 5, 6, -1, -6, -7, 2**70, True, None, "a", 1.5, np.int64(2), Num(1.0), slice(None), slice(1, 3), slice(3, 1),
            slice(0, 6, 2), slice(None, None, -1), slice(-2, None), slice(9, 99))
    for k in keys:
        x, y = outcome(operator.getitem, a, k), outcome(operator.getitem, b, k)
        assert (x if isinstance(x, tuple) else list(x)) == (y if isinstance(y, tuple) else list(y)), k
        for v in ((1, 2), (1.5, Num(2.0)), [1, 2], (1,), ("a", 2), 5, None):
            assert outcome(operator.setitem, a, k, v) == outcome(operator.setitem, b, k, v), (k, v)
        assert outcome(operator.delitem, a, k) == outcome(operator.delitem, b, k), k
        assert list(a) == list(b)
    assert len(a) == len(b)


def test_odd_method_arguments():
    pts = points(random.Random(2), 4)
    for name, calls in {
        "compact": (("a",), (None,), (1, 2)),
        "tolist": (("a",), (None,), (1.5,), (1, 2)),
        "transform": ((), (1,), ((1, 2, 3),), ((1, 2, 3, 4, 5, "a"),), ([1, 2, 3, 4, 5, 6],), ((1, 0, 0, 0, 1, 0), "a"), ((1, 0, 0, 0, 1, 0), 1, 2)),
        "getbbox": ((1,),),
        "map": ((), (3,), (lambda x: x,), (lambda x, y: x,), (lambda x, y: (x,),), (lambda x, y: ("a", y),), (lambda x, y: [x, y],)),
    }.items():
        for args in calls:
            a, b = RealPath.Path(pts), OurPath.Path(pts)
            assert repr(outcome(getattr(a, name), *args)) == repr(outcome(getattr(b, name), *args)), (name, args)
    for p in (RealPath.Path(pts), OurPath.Path(pts)):
        with pytest.raises(ValueError, match="Path compacted during mapping"):
            p.map(lambda x, y: (p.compact(1000.0), y))


def test_buffers():
    for buf in (b"", b"1234", b"12345678" * 5, bytearray(24), array("f", range(8)), np.arange(12, dtype=np.float32).reshape(6, 2),
                np.arange(12, dtype=np.float32).reshape(6, 2)[::2]):
        x, y = outcome(RealPath.Path, buf), outcome(OurPath.Path, buf)
        assert bits(x) == bits(y)


def test_odd_outline_arguments():
    for name, calls in {
        "move": ((), (1,), (1, "a"), (1, 2, 3)), "line": ((), (1,), (1, "a"), (1, 2)), "curve": ((), (1, 2, 3, 4, 5), (1, 2, 3, 4, 5, None)),
        "close": ((), (1,)), "transform": ((), (1,), ((1, 0, 0, 0, 1, 0),)),
    }.items():
        for args in calls:
            assert outcome(getattr(RealImage.core.outline(), name), *args) == outcome(getattr(OurImage.core.outline(), name), *args), (name, args)
