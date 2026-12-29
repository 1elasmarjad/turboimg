"""Effects Pillow doesn't have."""
from __future__ import annotations

from . import Image, ImageFilter

__all__ = ["glow"]


def glow(im: Image.Image, radius: float = 12, strength: float = 1.0, color="white") -> Image.Image:
    """Light that spreads.

    A picture without transparency blooms: a copy blurred by `radius` is screened over it, so bright parts shine
    onto what is around them. A picture with transparency (RGBA or LA) gets a halo in `color` around its shape,
    which stays inside the canvas: leave a margin of about twice the radius.

    `strength` multiplies the light, from 0 for none up to 255.

    With Pillow alone, the first is `ImageChops.screen(im, blurred)` and the second is
    `Image.alpha_composite(halo, im)`, where the halo's alpha is the blurred alpha of `im`.
    """
    if not 0 <= strength <= 255:
        raise ValueError("strength must be from 0 to 255")
    gain = round(strength * 256)
    blur = ImageFilter.GaussianBlur(radius)
    if im.mode in ("RGBA", "LA"):
        light = im.getchannel("A").filter(blur)
        if gain != 256:
            light = light.point([min(v * gain >> 8, 255) for v in range(256)])
        halo = Image.new(im.mode[:-1], im.size, color)
        halo.putalpha(light)
        return Image.alpha_composite(halo, im)
    if im.mode not in ("L", "RGB"):
        raise ValueError(f"cannot make {im.mode} images glow; convert to RGB or RGBA first")
    im.load()
    return im._new(im.im.screen_glow(im.filter(blur).im, gain))
