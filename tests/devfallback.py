"""Development only: sends core calls we have not written yet to the real Pillow.

`TI_FALLBACK=1` turns it on in the test runner. Every use is counted, so `report()` is the to-do
list. The shipped package never imports this file.
"""
from __future__ import annotations

import atexit
import collections
import ctypes
import glob
import importlib.machinery
import importlib.util
import json
import os
import sys
import types

used: collections.Counter = collections.Counter()
_RAW = {"RGB": "RGBX", "YCbCr": "YCbCrX"}


def _load_real(which="_imaging"):
    site = [p for p in sys.path if os.path.isdir(os.path.join(p, "PIL")) and "site-packages" in p]
    path = glob.glob(os.path.join(site[0], "PIL", which + ".*.so"))[0]
    loader = importlib.machinery.ExtensionFileLoader("_real_pil." + which, path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("_real_pil." + which, loader))
    loader.exec_module(mod)
    return mod


real = _load_real()
RealCore = type(real.new("L", (1, 1)))


def install() -> None:
    # The side extensions take capsules, and ours are real ones, so they need no wrapping.
    for side in ("_imagingmath", "_imagingmorph", "_imagingft", "_imagingcms", "_webp"):
        if importlib.util.find_spec("turboimg." + side) is None:
            used[side] += 1
            sys.modules["turboimg." + side] = _load_real(side)
    from turboimg import _imaging as ours

    Core = ours.ImagingCore

    def rows(im):
        """Real core for `im`, through the block pointer's raw rows."""
        out = real.new(im.mode, im.size)
        if im.xsize and im.ysize:
            _copy(im, out, to_real=True)
        if im.palette is not None and im.palette.size:
            pal = im.palette
            out.putpalette(pal.mode, "RGBA" if pal.mode == "RGBA" else "RGBX", bytes(pal.data[: pal.size * 4]))
        return out

    get_ptr = ctypes.pythonapi.PyCapsule_GetPointer
    get_ptr.restype, get_ptr.argtypes = ctypes.c_void_p, (ctypes.py_object, ctypes.c_char_p)

    def _rowtable(core):
        # struct ImagingMemoryInstance: mode,type,depth,bands,xsize,ysize (6 ints), palette*,
        # image8**, image32**, image**
        base = get_ptr(core.ptr, b"Pillow Imaging")
        return ctypes.cast(ctypes.c_void_p.from_address(base + 24 + 24).value, ctypes.POINTER(ctypes.c_void_p))

    def _copy(im, core, to_real):
        table, n = _rowtable(core), im.linesize
        base = im.buf.ptr if to_real else im.wptr()
        for y in range(im.ysize):
            a, b = table[y], base + y * n
            ctypes.memmove(*((a, b) if to_real else (b, a)), n)

    def back(core):
        im = Core(core.mode, core.size)
        if im.xsize and im.ysize:
            _copy(im, core, to_real=False)
        if im.palette is not None:
            sync_palette(im, core)
        return im

    def sync_palette(im, core):
        mode = core.getpalettemode()
        data = core.getpalette(mode, "RGBA" if mode == "RGBA" else "RGBX")
        im.palette.mode, im.palette.size = mode, len(data) // 4
        im.palette.data[: len(data)] = data

    class Session:
        """One call's image arguments: converted going in, written back coming out."""

        def __init__(self):
            self.pairs = []

        def arg(self, x):
            if isinstance(x, Core):
                for ours_im, r in self.pairs:
                    if ours_im is x:
                        return r
                r = rows(x)
                self.pairs.append((x, r))
                return r
            if type(x) in (tuple, list):
                return type(x)(self.arg(v) for v in x)
            return x

        def sync(self):
            for im, r in self.pairs:
                if im.readonly:
                    continue
                if r.mode != im.mode:  # putpalette turns L into P in place
                    im.mode, im.palette = r.mode, Core(r.mode, (0, 0)).palette
                if im.xsize and im.ysize:
                    _copy(im, r, to_real=False)
                if im.palette is not None:
                    sync_palette(im, r)

    class Proxy:
        """A decoder, encoder, draw or font object that lives in the real Pillow."""

        def __init__(self, obj, session):
            self.__dict__.update(_o=obj, _s=session)

        def __getattr__(self, name):
            v = getattr(self._o, name)
            if not callable(v):
                return v

            def call(*a, **k):
                r = v(*[self._s.arg(x) for x in a], **k)
                self._s.sync()
                return wrap(r, self._s)

            return call

        def __setattr__(self, name, v):
            setattr(self._o, name, v)

        def __getitem__(self, i):
            return self._o[i]

        def __setitem__(self, i, v):
            self._o[i] = v
            self._s.sync()

        def __len__(self):
            return len(self._o)

    def wrap(r, s):
        if isinstance(r, RealCore):
            for im, x in s.pairs:
                if x is r:
                    return im
            return back(r)
        if type(r) in (tuple, list):
            return type(r)(wrap(v, s) for v in r)
        if type(r).__module__ in ("builtins", "NoneType") and type(r).__name__ not in (
            "ImagingDecoder", "ImagingEncoder", "ImagingDraw", "ImagingFont", "PixelAccess", "Path", "Outline",
        ):
            return r
        return Proxy(r, s)

    def method(name):
        def call(self, *a, **k):
            used[name] += 1
            s = Session()
            r = getattr(s.arg(self), name)(*[s.arg(x) for x in a], **k)
            s.sync()
            return wrap(r, s)

        return call

    def function(name):
        def call(*a, **k):
            used["core." + name] += 1
            s = Session()
            return wrap(getattr(real, name)(*[s.arg(x) for x in a], **k), s)

        return call

    for name in dir(RealCore):
        if not name.startswith("__") and not hasattr(Core, name):
            setattr(Core, name, method(name))
    if not hasattr(Core, "__iter__"):
        Core.__iter__ = lambda self: iter(rows(self))
    for name in dir(real):
        if not name.startswith("__") and (not hasattr(ours, name) or isinstance(getattr(ours, name), types.ModuleType)):
            v = getattr(real, name)
            setattr(ours, name, function(name) if callable(v) else v)


def _dump() -> None:
    if used and (d := os.environ.get("TI_FALLBACK_DIR")):
        with open(os.path.join(d, f"{os.getpid()}.json"), "w") as f:
            json.dump(used, f)


atexit.register(_dump)


def report(directory: str) -> str:
    """Totals over this process and every xdist worker that has exited."""
    total = collections.Counter(used)
    for path in glob.glob(os.path.join(directory, "*.json")):
        with open(path) as f:
            total.update(json.load(f))
    return "\n".join(f"{n:6d} {k}" for k, n in total.most_common())
