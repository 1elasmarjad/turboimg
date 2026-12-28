"""Reading and writing animations. Sizes shrink with the frame count so a case stays quick."""
import io

from bench import case, photo_bytes


def frames(P, size, n=16, mode="RGB", scale=3):
    """A photo with a box moving over it, plus one repeated frame."""
    w, h = size[0] // scale, size[1] // scale
    base = P.Image.frombytes("RGB", (w, h), photo_bytes((w, h)))
    out = []
    for i in range(n):
        im = base.copy()
        im.paste((200, i * 9, 30), (10 + 12 * i, 20 + 5 * i, 90 + 12 * i, 80 + 5 * i))
        out.append(im if mode == "RGB" else im.quantize(256) if mode == "P" else im.convert(mode))
    return out


def written(fmt, **opts):
    def setup(P, size):
        import types

        import PIL.Image

        real = types.SimpleNamespace(Image=PIL.Image)
        ims = frames(real, size, mode="P" if fmt == "GIF" else "RGB")
        out = io.BytesIO()
        ims[0].save(out, fmt, save_all=True, append_images=ims[1:], **opts)
        return out.getvalue()

    return setup


def save(fmt, **opts):
    def run(P, ims):
        out = io.BytesIO()
        ims[0].save(out, fmt, save_all=True, append_images=ims[1:], **opts)
        return out

    return run


case("animation", "gif save_all 16 P frames", lambda P, s: frames(P, s, mode="P"))(save("GIF"))
case("animation", "gif save_all 16 RGB frames", lambda P, s: frames(P, s))(save("GIF"))
case("animation", "webp save_all 8 lossless", lambda P, s: frames(P, s, 8))(save("WEBP", lossless=True, method=0))
case("animation", "webp save_all 8 lossy", lambda P, s: frames(P, s, 8))(save("WEBP"))


def read_all(P, data):
    im = P.Image.open(io.BytesIO(data))
    for i in range(im.n_frames):
        im.seek(i)
        im.load()


case("animation", "gif read 16 frames", written("GIF"))(read_all)
case("animation", "webp read 16 frames", written("WEBP"))(read_all)
