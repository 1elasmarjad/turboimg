"""Images as Arrow arrays, both ways, with the consumers' habits that go wrong: releasing late, on other threads,
after the image is gone or changed."""
import gc
import threading

import PIL.Image as RI
import pytest

import turboimg.Image as OI

pa = pytest.importorskip("pyarrow")

MODES = ("L", "I", "F", "I;16", "LA", "La", "PA", "RGB", "RGBA", "RGBX", "CMYK", "YCbCr", "HSV", "LAB")


def picture(I, mode, size=(37, 21)):
    n = size[0] * size[1]
    data = bytes(i * 37 % 251 for i in range(n * 4))
    if mode in ("LA", "La", "PA"):
        return I.frombytes("RGBA", size, data).convert("LA").convert(mode) if mode != "LA" else I.frombytes("RGBA", size, data).convert("LA")
    return I.frombytes(mode, size, data[: len(I.new(mode, size).tobytes())])


@pytest.mark.parametrize("mode", MODES)
def test_same_array(mode):
    (rs, ra), (os_, oa) = (picture(I, mode).__arrow_c_array__() for I in (RI, OI))
    real, ours = pa.Array._import_from_c_capsule(rs, ra), pa.Array._import_from_c_capsule(os_, oa)
    assert ours.type == real.type
    assert ours.equals(real)
    a, b = (pa.field(picture(I, mode)) for I in (RI, OI))
    assert a.equals(b, check_metadata=True) and a.metadata == b.metadata


@pytest.mark.parametrize("mode", MODES)
def test_back_and_across(mode):
    real, ours = picture(RI, mode), picture(OI, mode)
    for source in (real, ours, pa.array(ours)):
        im = OI.fromarrow(source, mode, ours.size)
        assert im.tobytes() == real.tobytes()
        assert im.readonly
        im.putpixel((0, 0), 0 if len(im.getbands()) == 1 else (0,) * len(im.getbands()))
        assert ours.tobytes() == real.tobytes()
    assert RI.fromarrow(ours, mode, ours.size).tobytes() == real.tobytes()


def test_array_outlives_image():
    for _ in range(50):
        im = picture(OI, "RGB", (300, 200))
        want = im.convert("RGBA").tobytes()
        array = pa.array(im)
        im.paste((1, 2, 3), (0, 0, 300, 200))
        del im
        gc.collect()
        OI.new("RGB", (300, 200), 9).load()
        assert array.flatten().to_numpy().tobytes() == want


def test_release_on_other_threads():
    arrays = [pa.array(picture(OI, "RGB")) for _ in range(200)]

    def work():
        while arrays:
            try:
                arrays.pop()
            except IndexError:
                return

    threads = [threading.Thread(target=work) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


def test_unused_capsules():
    for _ in range(100):
        picture(OI, "RGB").__arrow_c_array__()
        picture(OI, "L").__arrow_c_schema__()


def test_empty_and_errors():
    for size in ((0, 0), (0, 5)):
        results = []
        for I in (RI, OI):
            try:
                results.append(I.fromarrow(I.new("RGB", size), "RGB", size).size)
            except Exception as e:  # noqa: BLE001
                results.append((type(e), str(e)))
        assert results[0] == results[1]
    for mode, size in (("RGB", (5, 5)), ("L", (37, 21)), ("nope", (37, 21)), ("RGB", (-1, 5)), ("F", (37, 21))):
        errors = []
        for I in (RI, OI):
            with pytest.raises(Exception) as e:  # noqa: PT011
                I.fromarrow(picture(RI, "RGB"), mode, size)
            errors.append((e.type, str(e.value)))
        assert errors[0] == errors[1]
    for I in (RI, OI):
        with pytest.raises(ValueError):
            I.core.new_arrow("L", (2, 2), object(), object())
