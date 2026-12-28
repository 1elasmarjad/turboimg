"""quantize, and conversions to a palette or to dithered black and white."""
from __future__ import annotations


def to_palette(im, mode, palette, dither, out):
    if im.mode not in ("L", "RGB", "RGBX", "RGBA", "RGBa"):
        raise ValueError("conversion not supported")
    raise NotImplementedError


def install(cls) -> None:
    pass
