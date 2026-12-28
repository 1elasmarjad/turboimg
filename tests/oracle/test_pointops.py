import PIL.ImageChops
import pytest
import turboimg.ImageChops
from parity import SIZES, both, same


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("mode", ["L", "RGB", "RGBA", "CMYK"])
def test_invert(mode, size):
    a, b = both(mode, size)
    same(PIL.ImageChops.invert(a), turboimg.ImageChops.invert(b))
