"""The image object and its memory: sharing, freeing, reuse, odd arguments. No Pillow involved."""
import gc
import sys
import threading

import pytest

import turboimg.Image as Image
from turboimg._core.buffers import Buffer, clear, held
from turboimg._core.image import ImagingCore


def test_buffer():
    b = Buffer(100, zero=True)
    assert (b.nbytes, b.shares, b.stable, b.ptr % 64) == (100, 1, True, 0)
    big = Buffer(1 << 20, True)
    part = big.part(64, 128)
    assert (part.ptr, part.nbytes, big.shares, part.shares, part.stable) == (big.ptr + 64, 128, 2, 2, True)
    del part
    assert big.shares == 1
    owner = bytearray(10)
    refs = sys.getrefcount(owner)
    lent = Buffer.borrowed(1234, 10, owner)
    assert (lent.ptr, lent.stable, sys.getrefcount(owner)) == (1234, False, refs + 1)
    del lent
    assert sys.getrefcount(owner) == refs


def test_blocks_come_back():
    clear()
    b = Buffer(1 << 20)
    at = b.ptr
    del b
    assert held() == 1 << 20
    b = Buffer((1 << 20) - 100, zero=True)  # the same size class
    assert b.ptr == at and held() == 0
    import ctypes

    ctypes.memset(at, 7, 100)
    del b
    assert ctypes.string_at(Buffer(1 << 20, zero=True).ptr, 200) == bytes(200)
    clear()
    assert held() == 0


@pytest.mark.parametrize("args, error", [
    (("nope", (1, 1)), ValueError), (("L", (-1, 1)), ValueError), (("L", (1, -1)), ValueError), (("L", (1,)), ValueError),
    (("L", 5), TypeError), (("L", ("a", 1)), TypeError), (("L", (2**40, 1)), MemoryError), (("L", (2**70, 1)), MemoryError),
    (("RGB", (2**28, 2**62)), MemoryError), ((None, (1, 1)), ValueError),
])
def test_refuses(args, error):
    with pytest.raises(error):
        ImagingCore(*args)


def test_sizes_and_attributes():
    im = ImagingCore("RGB", [3, 2])
    assert (im.size, im.xsize, im.ysize, im.linesize, im.nbytes, im.bands, im.pixelsize) == ((3, 2), 3, 2, 12, 24, 3, 4)
    assert im.palette is None and im.plan is None and im.readonly == 0
    p = ImagingCore("P", (3, 2))
    q = p.copy()
    assert q.buf is p.buf and p.buf.shares == 2 and q.palette is not p.palette
    q.wptr()
    assert q.buf is not p.buf and p.buf.shares == q.buf.shares == 1
    assert (p.like("L", (5, 1)).mode, p.like(size=(5, 1)).size) == ("L", (5, 1))


def test_sharing_after_every_kind_of_write():
    for write in (lambda im: im.putpixel((1, 1), (9, 9, 9)), lambda im: im.paste((9, 9, 9), (1, 1, 2, 2)),
                  lambda im: im.paste(Image.new("RGB", (1, 1), (9, 9, 9)), (1, 1)), lambda im: im.load().__setitem__((1, 1), (9, 9, 9))):
        a = Image.new("RGB", (20, 20), (1, 2, 3))
        b = a.copy()
        write(b)
        assert a.getpixel((1, 1)) == (1, 2, 3) and b.getpixel((1, 1)) == (9, 9, 9)
    a = Image.new("RGB", (20, 20), (1, 2, 3))
    a.paste(a, (3, 3))
    assert a.tobytes() == bytes((1, 2, 3)) * 400


def test_nothing_leaks():
    def work(n):
        im = Image.new("RGB", (40, 40), (1, 2, 3))
        big = Image.new("RGB", (300, 300))
        for i in range(n):
            Image.new("P", (9, 9), 3).copy()
            im.crop((1, 1, 9, 9)).resize((5, 5))
            im.paste((i % 256, 2, 3), (0, 0, 4, 4))
            im.paste(big.crop((0, 0, 5, 5)), (2, 2))
            im.load()[1, 1] = im.getpixel((2, 2))
            big.point(lambda v: 255 - v).copy()  # planned, and never run
            big.split()[1].getbbox()
            for bad in (lambda: im.crop((5, 5, 1, 1)), lambda: im.im.crop(3), lambda: im.im.paste("x", (0, 0, 1, 1)),
                        lambda: ImagingCore("L", (1, "x")), lambda: im.getpixel((99, 99)), lambda: im.im.putpixel((0, 0), "x")):
                with pytest.raises((TypeError, ValueError, IndexError)):
                    bad()

    work(20)
    gc.collect()
    before = sys.getallocatedblocks()
    counts = [sys.getrefcount(o) for o in ("RGB", "P", ImagingCore)]
    work(300)
    gc.collect()
    assert sys.getallocatedblocks() - before < 60
    assert all(abs(sys.getrefcount(o) - n) < 20 for o, n in zip(("RGB", "P", ImagingCore), counts))


def test_a_cycle_through_an_image_is_collected():
    import weakref

    im = ImagingCore("L", (4, 4))
    im.layout = holder = [im]  # any object that points back
    seen = weakref.ref(im)
    del im, holder
    gc.collect()
    assert seen() is None


def test_threads():
    wrong = []

    def run(seed):
        for i in range(150):
            v = (seed * 31 + i) % 256
            im = Image.new("RGB", (200, 200), (v, 0, 0)).point(lambda x: 255 - x)
            if im.crop((10, 10, 60, 60)).getextrema() != ((255 - v,) * 2, (255, 255), (255, 255)) or Image.new("L", (300, 300)).getbbox():
                wrong.append((seed, i))

    shared = Image.new("L", (2000, 2000), 3).point(lambda x: x + 1)

    def read():
        if shared.getextrema() != (4, 4):
            wrong.append("shared")

    threads = [threading.Thread(target=run, args=(s,)) for s in range(6)] + [threading.Thread(target=read) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not wrong


def test_iterating():
    im = Image.effect_noise((90, 70), 40)
    im = Image.merge("RGBA", (im, im.rotate(90), im.transpose(0), im.point(lambda v: v // 64)))
    raw = im.tobytes()
    want = [tuple(raw[i:i + 4]) for i in range(0, len(raw), 4)]
    it = iter(im.im)
    im.paste(0, (0, 0, 90, 70))  # the iterator keeps showing what was there
    assert next(it) == want[0]
    assert getattr(it, "__length_hint__", lambda: len(want) - 1)() == len(want) - 1
    assert list(it) == want[1:] and list(it) == []
    assert list(ImagingCore("RGB", (0, 5))) == []
