"""getpixel, putpixel, pixel_access, putdata, getband/putband/split/merge/fillband/setalpha, fill,
palette methods, paste, crop, expand, offset, arrow, map_buffer, storage stats."""
from __future__ import annotations


class PixelAccess:
    """`im.load()[x, y]`. Every operation makes one, so building it must cost nothing."""

    __slots__ = ("im", "readonly")

    def __init__(self, im, readonly=0):
        self.im, self.readonly = im, readonly

    def __getitem__(self, xy):
        return self.im.getpixel(xy)

    def __setitem__(self, xy, color):
        if self.readonly:
            raise ValueError("image is readonly")
        self.im.putpixel(xy, color)


def pixel_access(self, readonly=0):
    return PixelAccess(self, readonly)


def install(cls, module) -> None:
    cls.pixel_access = pixel_access
