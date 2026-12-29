"""Windows only: bitmaps, metafiles, grabs and windows against Pillow's."""
import ctypes
import sys
from pathlib import Path

import pytest

if sys.platform != "win32":
    pytest.skip("Windows only", allow_module_level=True)

import PIL.Image
import PIL.ImageGrab
import PIL.ImageWin

import turboimg.Image
import turboimg.ImageGrab
import turboimg.ImageWin

BOTH = ((PIL.Image, PIL.ImageWin), (turboimg.Image, turboimg.ImageWin))


def picture(Image, mode, size):
    base = Image.effect_mandelbrot(size, (-2, -1.5, 1, 1.5), 60)
    if mode == "RGB":
        return Image.merge("RGB", (base, base.rotate(180), base.transpose(0)))
    return base.convert(mode)


@pytest.mark.parametrize("mode", ["1", "L", "RGB"])
@pytest.mark.parametrize("size", [(1, 1), (7, 5), (64, 48), (301, 200)])
def test_dib(mode, size):
    seen = []
    for Image, ImageWin in BOTH:
        dib = ImageWin.Dib(picture(Image, mode, size))
        whole = dib.tobytes()
        part = picture(Image, mode, (max(1, size[0] // 2), max(1, size[1] // 2)))
        x, y = size[0] - part.width, (size[1] - part.height) // 2
        dib.paste(part, (x, y, x + part.width, y + part.height))
        seen.append((dib.mode, dib.size, whole, dib.tobytes()))
    assert seen[0] == seen[1]


@pytest.mark.parametrize("box", [(-1, 0, 9, 10), (0, -1, 10, 9), (0, 0, 5, 5), (95, 0, 105, 10), (0, 95, 10, 105), (3, 3, 0, 0)])
def test_dib_boxes(box):
    seen = []
    for Image, ImageWin in BOTH:
        dib = ImageWin.Dib("RGB", (100, 100))
        try:
            dib.paste(Image.new("RGB", (10, 10), "red"), box)
            seen.append(dib.tobytes())
        except ValueError as e:
            seen.append(str(e))
    assert seen[0] == seen[1]


def test_draw_to_a_memory_context():
    gdi = ctypes.WinDLL("gdi32")
    for f in (gdi.CreateCompatibleDC, gdi.SelectObject, gdi.DeleteDC):
        f.restype, f.argtypes = ctypes.c_void_p, [ctypes.c_void_p] * (2 if f is gdi.SelectObject else 1)
    seen = []
    for Image, ImageWin in BOTH:
        source = ImageWin.Dib(picture(Image, "RGB", (80, 60)))
        dc = gdi.CreateCompatibleDC(None)
        info = (ctypes.c_uint32 * 10)(40, 120, 90, 1 | 24 << 16)
        bits = ctypes.c_void_p()
        gdi.CreateDIBSection.restype = ctypes.c_void_p
        gdi.CreateDIBSection.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint]
        bitmap = gdi.CreateDIBSection(dc, info, 0, ctypes.byref(bits), None, 0)
        gdi.SelectObject(dc, bitmap)
        source.expose(dc)
        first = ctypes.string_at(bits, 360 * 90)
        source.draw(dc, (10, 5, 110, 85), (4, 4, 70, 50))
        gdi.GdiFlush()
        seen.append((first, ctypes.string_at(bits, 360 * 90), source.query_palette(dc)))
        gdi.DeleteDC(dc)
        gdi.DeleteObject(ctypes.c_void_p(bitmap))
    assert seen[0] == seen[1]
    assert seen[0][0] != seen[0][1]


def test_wrong_input():
    for Image, _ in BOTH:
        with pytest.raises(ValueError, match="image has wrong mode"):
            Image.core.display("P", (4, 4))
        with pytest.raises(ValueError, match="wrong size"):
            Image.core.display("L", (4, 4)).frombytes(b"123")
        with pytest.raises(OSError, match="cannot load metafile"):
            Image.core.drawwmf(b"nothing", (10, 10), (0, 0, 1, 1))
        with pytest.raises(ValueError, match="invalid dimensions"):
            Image.core.drawwmf(b"nothing", (65536, 10), (0, 0, 1, 1))
    assert PIL.Image.core.display_mode() == turboimg.Image.core.display_mode()


def test_metafiles():
    import os

    root = os.environ.get("PILLOW_SRC")
    files = sorted(p for p in Path(root or ".").glob("Tests/images/*.?mf"))
    if not files:
        pytest.skip("needs PILLOW_SRC")
    for path in files:
        seen = []
        for Image, _ in BOTH:
            try:
                with Image.open(path) as im:
                    seen.append((im.size, im.info, im.convert("RGB").tobytes()))
            except Exception as e:
                seen.append((type(e).__name__, str(e)))
        assert seen[0] == seen[1], path.name


def test_grabs_have_pillows_shape():
    # The screen may change between two grabs, so only sizes and offsets can be compared.
    for how in ({}, {"all_screens": True}, {"include_layered_windows": True}, {"bbox": (10, 20, 50, 80)}):
        a, b = PIL.ImageGrab.grab(**how), turboimg.ImageGrab.grab(**how)
        assert (a.mode, a.size) == (b.mode, b.size)
    assert PIL.Image.core.grabclipboard_win32() == turboimg.Image.core.grabclipboard_win32()


def test_window_events():
    """A window reports its paint, resize and destroy events, and the loop ends when it closes."""
    user = ctypes.WinDLL("user32")
    user.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
    seen = []

    class Window(turboimg.ImageWin.Window):
        def ui_handle_damage(self, *box):
            seen.append("damage")

        def ui_handle_clear(self, dc, *box):
            seen.append("clear")
            assert dc

        def ui_handle_repair(self, dc, *box):
            seen.append("repair")
            user.PostMessageW(self.hwnd, 0x10, 0, 0)  # WM_CLOSE

        def ui_handle_resize(self, width, height):
            seen.append("resize")

        def ui_handle_destroy(self):
            seen.append("destroy")

    window = Window("turboimg test", 200, 150)
    user.PostMessageW(window.hwnd, 5, 0, 100 << 16 | 120)  # WM_SIZE
    window.mainloop()
    assert seen[-1] == "destroy"
    assert {"damage", "clear", "repair", "resize"} <= set(seen)
