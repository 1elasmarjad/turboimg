import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
if os.environ.get("TI_FALLBACK"):
    import devfallback

    devfallback.install()


# Where Pillow itself gives something else on Windows. turboimg gives the Linux result everywhere.
_WINDOWS = {
    "test_quantize.py::test_rgba_octree": "octree",
    "test_quantize.py::test_many_colours": "octree", "test_quantize.py::test_random": "octree",
    "test_point.py::test_odd_tables[None-lut9]": "long", "test_point.py::test_odd_tables[L-lut9]": "long",
    "test_point.py::test_odd_tables[I-lut9]": "long", "test_point.py::test_odd_tables[nope-lut9]": "long",
    "test_draw.py::test_coordinates_past_every_integer": "long",
    "test_gif.py::test_animation_bytes[RGBA-": "octree", "test_smallcodecs.py::test_bit[31-0]": "long",
    "test_smallcodecs.py::test_bit[31-1]": "long",
} | {f"test_tiff.py::test_decode[{how}-hopper_webp.tif]": "webp" for how in ("plain", "forced")} | {
    f"test_tiff.py::test_encode[{mode}-webp]": "webp" for mode in ("RGB", "RGBA", "RGBX", "CMYK", "YCbCr")
} | {
    f"test_gif.py::test_fixture_frames_and_resave[{name}.gif]": "octree"
    for name in ("chi", "dispose_bgnd_rgba", "dispose_bgnd_transparency", "dispose_none_load_end")
} | {f"test_quantize.py::test_rgb[size{i}-2]": "octree" for i in range(1, 12)}
_REASONS = {
    "webp": "Pillow's libtiff has WebP on Windows only",
    "zstd": "before Python 3.14 the engine's own compressor writes these, whose bytes differ from libzstd's (and Pillow on Windows has none)",
    "octree": "Pillow sorts octree colours with the C library's qsort, which orders ties its own way on Windows",
    "long": "a C long has 32 bits on Windows, so Pillow refuses numbers there that it takes elsewhere",
}


def pytest_collection_modifyitems(items):
    if sys.version_info < (3, 14):
        for item in items:
            if "test_tiff.py::test_encode" in item.nodeid and item.nodeid.endswith("-zstd]"):
                item.add_marker(pytest.mark.skip(reason=_REASONS["zstd"]))
    if sys.platform != "win32":
        return
    for item in items:
        for name, why in _WINDOWS.items():
            if name in item.nodeid:
                item.add_marker(pytest.mark.skip(reason=_REASONS[why]))
