"""Replaces Pillow's `_webp` C module, which wraps libwebp: reading and writing WebP files."""
from ._core import webpanim, webpread, webpwrite
from ._core.cargs import parse

webpdecoder_version = "1.6.0"  # the libwebp whose pixels the decoder matches

WebPAnimDecoder = webpread.WebPAnimDecoder


class WebPAnimEncoder(webpanim.WebPAnimEncoder):
    def __init__(self, *args):
        background = webpanim.integer(args[1]) if len(args) > 1 else 0
        w, h, _, *rest = parse((*args[:1], 0, *args[2:]), "(ii)iiiiiii")
        super().__init__((w, h), background, *rest)

    def add(self, *args) -> None:
        _, *rest = parse(args, "Oiiffi:add")
        super().add(args[0], *rest)


def WebPEncode(*args) -> bytes:
    if len(args) != 9:
        raise TypeError(f"WebPEncode() takes exactly 9 arguments ({len(args)} given)")
    im, lossless, quality, alpha_quality, icc, method, exact, exif, xmp = args
    lossless, quality, alpha_quality, method, exact = parse(
        (lossless, quality, alpha_quality, method, exact), "iffii:WebPEncode")
    return webpwrite.webp_encode(im, lossless, quality, alpha_quality, icc, method, exact, exif, xmp)
