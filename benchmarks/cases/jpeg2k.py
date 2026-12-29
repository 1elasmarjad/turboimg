"""JPEG 2000 decode and encode, exact and lossy, whole and in tiles."""
import io

from bench import case, encoded, of_mode, photo


def decode(name, reduce=0, **opts):
    @case("jpeg2k", f"decode {name}", encoded("JPEG2000", **opts))
    def _(P, data):
        im = P.Image.open(io.BytesIO(data))
        if reduce:
            im.reduce = reduce
        im.load()
        return im


LOSSY = {"irreversible": True, "quality_mode": "rates", "quality_layers": [20]}

decode("exact")
decode("exact, a quarter of the size", reduce=2)
decode("lossy 20:1", **LOSSY)
decode("lossy 20:1 in tiles", tile_size=(512, 512), **LOSSY)


def encode(name, setup=photo, **opts):
    @case("jpeg2k", f"encode {name}", setup)
    def _(P, im):
        im.save(io.BytesIO(), "JPEG2000", **opts)


encode("exact")
encode("exact grey", of_mode("L"))
encode("exact RGBA", of_mode("RGBA"))
encode("lossy 20:1", **LOSSY)
encode("lossy 20:1 in tiles", tile_size=(512, 512), **LOSSY)
