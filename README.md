<img src="assets/icon.svg" width="64" height="64" alt="turboimg logo">

# turboimg: fast image processing for Python and Node.js

turboimg is a faster [Pillow](https://github.com/python-pillow/Pillow) for Python and a faster
[sharp](https://github.com/lovell/sharp) for Node.js. You keep the API you already use and change the import. Underneath
is one multithreaded SIMD image engine, written in [Blood](https://github.com/anomalyco/blood), that opens, resizes, crops,
filters, converts and saves JPEG, PNG, WebP, GIF and TIFF.

![Bar chart of whole image jobs, turboimg against Pillow 13: PNG to half size to PNG is 53.5 times faster, JPEG to half size to JPEG 13.9 times, JPEG thumbnail 5.5 times, opening WebP 3.1 times](assets/speed.svg)

- **8.0x faster than Pillow** on average over 439 operations, and 8.4x over 11 whole jobs.
- **6.8x faster than pyvips** over the same 11 jobs.
- **6.1x faster than sharp** over 23 jobs run one at a time, 3.8x with eight at once.
- **Pillow's results.** Pixels and most saved files are compared with Pillow 13.0.0 byte for byte
  ([exceptions](#known-differences)), and Pillow's and sharp's own test suites run against turboimg.

The averages are geometric means, measured on one 16-core desktop PC. [Benchmarks](#benchmarks) has every table, the slow cases included.

> [!NOTE]
> turboimg is version 0.1 and isn't on PyPI or npm yet, so for now you [build it from source](#install).

## Python: a faster Pillow

Change `from PIL import Image` to `from turboimg import Image`. The other modules keep their names too: `ImageDraw`,
`ImageFilter`, `ImageOps`, `ImageEnhance`, `ImageChops` and the rest.

```python
from turboimg import Image, ImageFilter
from turboimg.effects import glow

im = Image.open("photo.jpg")
im.thumbnail((800, 800))
im.filter(ImageFilter.GaussianBlur(4)).save("small.webp")
glow(im, radius=20).save("glow.png")      # not in Pillow
```

## Node.js: a faster sharp

Change `require("sharp")` to `require("turboimg")`.

```js
const sharp = require("turboimg");
await sharp("photo.jpg").resize(800).webp().toFile("small.webp");
```

[`bindings/node/README.md`](bindings/node/README.md) lists the formats it covers and what differs from sharp.

## Install

You need 64-bit Linux (glibc 2.34 or newer, such as Ubuntu 22.04 or Debian 12) or Windows, a CPU with AVX2 (Intel since 2013, AMD since 2015), Python 3.11 or newer or Node.js 20.9 or
newer, and the [build tools](#build-and-test).

```sh
git clone https://github.com/1elasmarjad/turboimg
cd turboimg
pip install ./bindings/python       # Python
tools/dev.sh node-build             # Node.js on Linux; on Windows run tools\windows\build_node.ps1
npm install ./bindings/node         # run this one in your own project, with the path to the checkout
```

## Benchmarks

### Against Pillow, one operation at a time

Speed against Pillow 13.0.0, measured with `benchmarks/bench.py` on 1920x1080 pictures. A case's speed is Pillow's median
time divided by turboimg's.

<!-- pillow table -->
| Area | Cases | Geometric mean | Lowest | Highest |
|---|---:|---:|---:|---:|
| filters | 20 | **100.6x** | 14.0x | 3441x |
| png | 33 | **19.3x** | 2.3x | 210x |
| jpeg2k | 9 | **18.7x** | 9.5x | 27x |
| pointops | 2 | **15.8x** | 2.3x | 110x |
| geometry | 77 | **12.1x** | 0.9x | 78x |
| chains | 6 | **10.9x** | 7.1x | 20x |
| color | 50 | **9.8x** | 0.9x | 683x |
| stats | 55 | **7.9x** | 0.9x | 116x |
| jpeg | 19 | **6.5x** | 4.4x | 13x |
| codecs | 26 | **6.5x** | 1.7x | 24x |
| animation | 6 | **4.9x** | 2.1x | 54x |
| access | 100 | **3.6x** | 0.8x | 55x |
| draw | 36 | **2.6x** | 0.9x | 16x |
| all | 439 | **8.0x** | | |
<!-- end -->

17 of the 439 cases run at 100x or more, and 8 are slower than Pillow, none by more than 0.012 ms. The small gains are
where little is left to win: copies run at the speed of memory, and calls on tiny images cost about what a Python call costs.

Small pictures gain less, because more of each call is Python. At 400x300 the average is 3.7x, and 21 of 438 cases are slower.
At 64x64 it is 1.9x, and 95 of 437 are slower, most of them by a few microseconds.

### Against Pillow and pyvips, whole jobs

Whole jobs, from file bytes to file bytes or pixels, against Pillow and pyvips (`benchmarks/vs_vips.py`):

| Job | Pillow ms | pyvips ms | turboimg ms | vs Pillow | vs pyvips |
|---|---:|---:|---:|---:|---:|
| jpg → pixels | 5.48 | 6.26 | 0.96 | 5.7x | **6.5x** |
| png → pixels | 26.32 | 25.82 | 2.67 | 9.9x | **9.7x** |
| webp → pixels | 12.55 | 21.94 | 4.03 | 3.1x | **5.4x** |
| jpg → thumb → jpg | 7.37 | 6.67 | 1.34 | 5.5x | **5.0x** |
| jpg → half → jpg | 21.23 | 11.32 | 1.53 | 13.9x | **7.4x** |
| jpg → half → webp | 44.55 | 34.07 | 6.47 | 6.9x | **5.3x** |
| png → half → png | 218.17 | 60.10 | 4.08 | 53.5x | **14.7x** |
| jpg → blur → jpg | 38.10 | 12.37 | 2.20 | 17.3x | **5.6x** |
| jpg → turn → jpg | 9.08 | 11.57 | 1.67 | 5.4x | **6.9x** |
| jpg → grey → jpg | 7.39 | 8.68 | 1.41 | 5.2x | **6.2x** |
| jpg → invert → jpg | 9.27 | 8.55 | 1.50 | 6.2x | **5.7x** |

### Against sharp in Node.js

The Node package against sharp 0.35.6 (`benchmarks/sharp_bench.mjs`). "Eight at once" compares jobs per second with eight
running side by side, as on a server. The gain is usually smaller there, because the jobs already share the cores:

| Job | sharp ms | turboimg ms | One job | Eight at once |
|---|---:|---:|---:|---:|
| metadata jpeg | 0.136 | 0.010 | **13.1x** | 7.0x |
| metadata png | 0.106 | 0.011 | **10.0x** | 3.2x |
| jpeg to jpeg, 720 wide | 13.886 | 1.807 | **7.7x** | 3.9x |
| jpeg to mozjpeg, 720 wide | 36.053 | 4.732 | **7.6x** | 4.3x |
| jpeg to mozjpeg, full size | 275.154 | 15.749 | **17.5x** | 6.8x |
| jpeg to jpeg, 200x200 | 7.974 | 0.953 | **8.4x** | 4.3x |
| small jpeg to jpeg, 200 wide | 2.965 | 0.554 | **5.3x** | 8.4x |
| jpeg to webp, 720 wide | 39.690 | 7.696 | **5.2x** | 3.2x |
| jpeg to png, 720 wide | 18.540 | 4.385 | **4.2x** | 2.0x |
| jpeg to jpeg, full size | 30.324 | 3.778 | **8.0x** | 3.9x |
| jpeg to webp, full size | 338.852 | 38.096 | **8.9x** | 3.1x |
| png to png, 720 wide | 25.880 | 8.173 | **3.2x** | 1.9x |
| png to webp, 720 wide | 80.805 | 28.133 | **2.9x** | 1.8x |
| webp to jpeg, 320 wide | 10.677 | 7.141 | **1.5x** | 1.6x |
| gif to png, 100 wide | 1.570 | 0.183 | **8.6x** | 33.6x |
| blur 5, jpeg out | 34.361 | 5.877 | **5.8x** | 3.0x |
| blur 5, raw out | 36.972 | 6.889 | **5.4x** | 1.9x |
| sharpen, jpeg out | 45.818 | 5.472 | **8.4x** | 4.1x |
| composite, jpeg out | 72.138 | 7.307 | **9.9x** | 4.8x |
| svg text over jpeg, 720 wide | 25.468 | 3.286 | **7.8x** | 4.6x |
| svg to png | 2.351 | 1.136 | **2.1x** | 1.8x |
| rotate 90, jpeg out | 30.832 | 6.017 | **5.1x** | 2.1x |
| stats | 13.555 | 3.259 | **4.2x** | 8.5x |

`benchmarks/sharp_wide.mjs` times nearly every format and operation at 64, 640 and 2000 pixels wide: 459 jobs, 5.9x on average, and
one of them slower than sharp ([list](benchmarks/results/sharp_wide.txt)).

All of it was measured on one PC (Core i7-13700K, Ubuntu under WSL 2) that also ran a few light background programs.
Fewer cores mean smaller gains. The raw figures are in [`benchmarks/results`](benchmarks/results).

## Known differences

- **Saved files:** PNG, ICO, WebP and deflate-compressed TIFF files hold other bytes than Pillow's, because the compressors are
  turboimg's own. Lossless formats still give exactly the same pixels. Lossy WebP doesn't: over 66 photos its files were 0-2%
  larger on average than Pillow's at the same quality setting, and equally close to the original (0.01 dB apart on average).
- **sharp's pixels** can differ by a rounding step from the real sharp's, and in a few cases by more.
- **Fonts, colour management and AVIF** in Python use the C extensions of an installed Pillow 13. Without one, those
  features report that they are missing, and the rest works.
- **Three tests** of Pillow's suite can't pass, for reasons listed in `tests/pillow_known_failures.txt`. The ones of sharp's are
  in `tests/sharp_known_failures.txt`.
- **AVIF and HEIF** aren't supported in the Node package. SVG is, except for vertical text, Indic scripts, colour emoji and
  a few filters.
- **Damaged files:** a corrupt LZMA strip in a TIFF is an error here, where Pillow sometimes accepts it.
- **The CPU** needs AVX2, so Intel from 2013 and AMD from 2015 on.
- On Windows, Pillow itself differs from its Linux version in a few places. turboimg gives the Linux result everywhere.

## Questions

**Is turboimg a drop-in replacement for Pillow?** For most code, yes: the Python layer is Pillow 13's own, on another engine.
Of Pillow's test suite, 5,914 tests pass on Linux and three fail, two of them because they look for the name "PIL".

**Is it a drop-in replacement for sharp?** For JPEG, PNG, WebP, GIF, TIFF and SVG input, mostly: 1,846 of sharp's tests pass and
16 fail, nearly all because AVIF and HEIF aren't supported.

**Why is it faster than Pillow?** It uses all cores and AVX2 instructions, has its own codecs, and skips work whose result
nobody reads. Pillow runs most operations on one thread.

**Does it use the GPU?** No, only the CPU.

**Does it run on macOS or ARM?** Not yet. It needs an x86-64 CPU with AVX2, and only Linux and Windows are tested.

**When does it not help?** Very small images, plain copies and crops, and drawing small text run at about Pillow's speed.
A server that already keeps every core busy gains less than the one-at-a-time numbers.

## Build and test

You need [Blood](https://github.com/anomalyco/blood) 0.0.26 and Clang 18 or newer.

```sh
tools/dev.sh build            # Linux: the engine and the Python package, in place
tools/dev.sh node-build       # Linux: the Node package, in place
tools/dev.sh oracle           # compares turboimg with the installed Pillow, byte for byte
tools/dev.sh pillow           # Pillow's own tests; PILLOW_SRC names a checkout of Pillow 13.0.0
tools/dev.sh sharp            # sharp's own tests; SHARP_SRC names a checkout of sharp 0.35.6
tools/dev.sh bench benchmarks/bench.py -k resize
```

On Windows, `tools\windows\build.ps1` and `tools\windows\build_node.ps1` need Blood and LLVM, but no Visual Studio.
`pip wheel ./bindings/python` makes a wheel. `AGENTS.md` explains how the code is laid out and how to work on it.

## Licence

MIT, with parts from Pillow (MIT-CMU) and sharp (Apache 2.0). `core/sharp`, which only the Node package contains, follows libvips
and is under the LGPL 2.1 or later; you can use the package in closed programs too. [`THIRD_PARTY.md`](THIRD_PARTY.md) lists whose
work this builds on, and what to know about HDR gain maps.
