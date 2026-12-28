"""All seven flips and turns, for every mode, against Pillow."""
import pytest
from parity import MODES, SIZES, both, same


@pytest.mark.parametrize("op", range(7))
@pytest.mark.parametrize("mode", MODES)
def test_transpose(mode, op):
    for size in [*SIZES, (8, 8), (16, 16), (15, 33), (16, 1), (1, 16), (31, 64), (1, 0), (0, 3)]:
        a, b = both(mode, size)
        same(a.transpose(op), b.transpose(op), f"{size} op {op}")


@pytest.mark.parametrize("op", range(7))
@pytest.mark.parametrize("mode", ["L", "I;16", "RGB", "P"])
def test_large(mode, op):
    for size in [(1920, 1080), (1077, 1915)]:
        a, b = both(mode, size)
        same(a.transpose(op), b.transpose(op), f"{size} op {op}")


@pytest.mark.parametrize("op", [7, -1, 1.5, "x"])
def test_errors(op):
    a, b = both("L", (4, 4))
    results = []
    for im in (a.im, b.im):
        with pytest.raises((ValueError, TypeError)) as e:
            im.transpose(op)
        results.append((e.type, str(e.value)))
    assert results[0] == results[1]
