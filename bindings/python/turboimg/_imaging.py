"""Stands in for Pillow's `_imaging` C extension. The work happens in Blood; see `_core`."""
from __future__ import annotations

import sys

from ._core import access, convert, draw, filters, geometry, gif, image, jpeg, jpeg2k, raw, rawcodecs, stats, tiffdecode, tiffencode, zipcodec
from ._core.native import lib
from ._version import __version__ as PILLOW_VERSION

DEFAULT_STRATEGY, FILTERED, HUFFMAN_ONLY, RLE, FIXED = 0, 1, 2, 3, 4
HAVE_LIBJPEGTURBO = HAVE_MOZJPEG = HAVE_LIBIMAGEQUANT = HAVE_ZLIBNG = HAVE_XCB = False
jpeglib_version = "6.2"
zlib_version = "1.3.1"
engine_abi = lib.ti_abi_version()

_module = sys.modules[__name__]
for _domain in (image, access, raw, convert, stats, geometry, filters, draw, jpeg, jpeg2k, zipcodec, gif, rawcodecs, tiffdecode, tiffencode):
    _domain.install(image.ImagingCore, _module)
if sys.platform == "win32":
    from ._core import win32

    win32.install(image.ImagingCore, _module)
del _domain, _module
