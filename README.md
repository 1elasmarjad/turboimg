<img src="assets/icon.svg" width="64" height="64" alt="">

# turboimg

A fast image engine written in [Blood](https://github.com/anomalyco/blood), behind two APIs you already know:

- **Python:** Pillow's. Change `from PIL import Image` to `from turboimg import Image`.
- **Node:** sharp's. Change `require("sharp")` to `require("turboimg")`.

Results are the same as the originals', and that is tested: turboimg's pixels and files are compared with Pillow 13.0.0's
byte for byte, and Pillow's and sharp's own test suites run against it.

```python
from turboimg import Image, ImageFilter
from turboimg.effects import glow

im = Image.open("photo.jpg")
im.thumbnail((800, 800))
im.filter(ImageFilter.GaussianBlur(4)).save("small.webp")
glow(im, radius=20).save("glow.png")      # not in Pillow
```

```js
const sharp = require("turboimg");
await sharp("photo.jpg").resize(800).webp().toFile("small.webp");
```

## How fast

Speed against Pillow 13.0.0, measured with `benchmarks/bench.py` on 1920x1080 pictures. A case's speed is Pillow's median
time divided by turboimg's.

<!-- pillow table -->
<!-- end -->

## Build and test

You need [Blood](https://github.com/anomalyco/blood) 0.0.26 and Clang 18 or newer.

```sh
tools/dev.sh build            # Linux: the engine and the Python package, in place
tools/dev.sh node-build       # Linux: also the Node package
tools/dev.sh oracle           # compares turboimg with the installed Pillow, byte for byte
tools/dev.sh pillow           # Pillow's own tests; PILLOW_SRC names a checkout of Pillow 13.0.0
tools/dev.sh sharp            # sharp's own tests; SHARP_SRC names a checkout of sharp 0.35.6
tools/dev.sh bench benchmarks/bench.py -k resize
```

On Windows, `tools\windows\build.ps1` and `tools\windows\build_node.ps1` need Blood and LLVM, but no Visual Studio.
`pip wheel ./bindings/python` makes a wheel. `AGENTS.md` explains how the code is laid out and how to work on it.

## Known differences

- **Fonts, colour management and AVIF** in Python use the C extensions of an installed Pillow 13. Without one, those
  features report that they are missing, and the rest works.
- **Three tests** of Pillow's suite can't pass, for reasons listed in `tests/pillow_known_failures.txt`. The ones of sharp's are
  in `tests/sharp_known_failures.txt`.
- **The CPU** needs AVX2, so Intel from 2013 and AMD from 2015 on.
- On Windows, Pillow itself differs from its Linux version in a few places. turboimg gives the Linux result everywhere.

## Licence

MIT, with parts from Pillow (MIT-CMU) and sharp (Apache 2.0). [`THIRD_PARTY.md`](THIRD_PARTY.md) lists whose work this builds
on, and one open question about libvips and the Node package that needs an answer before a release.
