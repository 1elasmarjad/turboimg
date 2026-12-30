# Whose work this builds on

The engine is new code in Blood, but it reproduces other libraries' results to the byte, and it was written with their
sources at hand. The texts of their licences are in [`licenses/`](licenses).

| Part of turboimg | Follows | Licence |
|---|---|---|
| `bindings/python/turboimg/*.py`, `core/ops/` | Pillow 13.0.0. The Python files are Pillow's own, edited where they met its C core | MIT-CMU |
| `bindings/node/lib/` | sharp 0.35.6. The JavaScript is sharp's own, edited where it met its C++ addon | Apache 2.0 |
| `core/codecs/jpeg*`, `core/asm/jpeg_*` | libjpeg-turbo and the Independent JPEG Group's library | IJG and modified BSD |
| `core/codecs/jpeg_encode/{trellis,weigh,dering,search}.blood` | mozjpeg | IJG and modified BSD |
| `core/codecs/webp/`, `core/codecs/vp8write/` | libwebp | BSD, with a patent grant |
| `core/sharp/{quantise,dither_map}.blood` | libimagequant 2.4.1, the BSD-licensed fork sharp uses | BSD |
| `core/codecs/tiff/` | libtiff | libtiff |
| `core/codecs/deflate/` (behaviour on damaged data) | zlib | zlib |
| `core/sharp/icc*` | Little CMS | MIT |
| `core/sharp/gain*` | libultrahdr | Apache 2.0 or MIT |
| `bindings/node/lib/profiles/cmyk.icm` | Graeme W. Gill's profile, as libvips ships it | public domain |
| JPEG 2000 | OpenJPEG | BSD |
| The RGBA resampler's design | Blood's `pkg/image` | MIT |
| `core/sharp/` | **libvips 8.18.8** | **LGPL 2.1 or later** |

This software is based in part on the work of the Independent JPEG Group.

Writing HDR gain maps uses a technique Adobe holds patents on and licenses separately; libultrahdr carries the notice
"This product includes Gain Map technology under license by Adobe". Read Adobe's terms before you build
a product on that feature. Only the Node package has it.

## libvips and the Node package

sharp gets its results from libvips, by John Cupitt and others, so `core/sharp/` repeats libvips' order of steps, constants
and rounding. The code is new and libvips isn't linked, but whoever wrote it had read libvips' source and in places followed it
closely. That folder is therefore under libvips' own licence, the LGPL 2.1 or later ([`core/sharp/LICENSE`](https://github.com/1elasmarjad/turboimg/blob/master/core/sharp/LICENSE)),
and the rest of the engine under the MIT licence. `core/sharp/svg/` was written from the SVG and CSS specifications and
by comparing pictures with the real sharp; nobody opened librsvg's source for it.

The engine in the Node package contains that folder. You may use the package in any program, closed ones too. If you pass it
on, keep the licences with it and let people have the source of the engine, changes included: it is all in
https://github.com/1elasmarjad/turboimg, with a tag for every release, and `tools/dev.sh node-build` builds it.

The Python package isn't affected: its engine is built without `core/sharp` (`tools/stage.py`).
