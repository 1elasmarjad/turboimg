"""Pillow has no glow, but the same steps done with Pillow give the pixels it must have."""
import PIL.Image as RI
import PIL.ImageChops as RC
import PIL.ImageFilter as RF
import pytest

import turboimg.Image as OI
from turboimg.effects import glow


def picture(I, mode, size):
    im = I.new(mode, size)
    n = len(im.tobytes())
    return I.frombytes(mode, size, bytes((i * 7919 + i // 251 * 31) % 256 if i // 977 % 3 else 0 for i in range(n)))


@pytest.mark.parametrize("strength", (0, 0.4, 1, 2.5, 255))
@pytest.mark.parametrize("size", ((1, 1), (33, 20), (900, 700)))
@pytest.mark.parametrize("mode", ("L", "RGB", "LA", "RGBA"))
def test_glow(mode, size, strength):
    real = picture(RI, mode, size)
    table = [min(v * round(strength * 256) >> 8, 255) for v in range(256)]
    if mode in ("L", "RGB"):
        light = real.filter(RF.GaussianBlur(5)).point(table * len(real.getbands()))
        want = RC.screen(real, light)
        got = glow(picture(OI, mode, size), 5, strength)
    else:
        color = 77 if mode == "LA" else (255, 80, 10)
        halo = RI.new(mode[:-1], size, color)
        halo.putalpha(real.getchannel("A").filter(RF.GaussianBlur(5)).point(table))
        want = RI.alpha_composite(halo, real)
        got = glow(picture(OI, mode, size), 5, strength, color)
    assert (got.mode, got.size, got.tobytes()) == (want.mode, want.size, want.tobytes())


def test_errors():
    with pytest.raises(ValueError):
        glow(OI.new("RGB", (5, 5)), strength=-1)
    with pytest.raises(ValueError):
        glow(OI.new("P", (5, 5)))
