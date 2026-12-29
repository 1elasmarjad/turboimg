# Whose work this builds on

The engine is new code in Blood, but it reproduces other libraries' results to the byte, and it was written with their
sources at hand. The texts of their licences are in [`licenses/`](licenses).

| Part of turboimg | Follows | Licence |
|---|---|---|
| `bindings/python/turboimg/*.py`, `core/ops/` | Pillow 13.0.0. The Python files are Pillow's own, edited where they met its C core | MIT-CMU |
| `bindings/node/lib/` | sharp 0.35.6. The JavaScript is sharp's own, edited where it met its C++ addon | Apache 2.0 |
| `core/codecs/jpeg*`, `core/asm/jpeg_*` | libjpeg-turbo and the Independent JPEG Group's library | IJG and modified BSD |
| `core/codecs/jpeg_encode/{trellis,weigh,dering,search}.blood` | mozjpeg | IJG and modified BSD |
| `core/codecs/webp/` | libwebp | BSD, with a patent grant |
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
"This product includes Gain Map technology under license by Adobe". Read Adobe's terms before shipping `core/sharp/gain*`.

## libvips needs a decision

sharp gets its results from libvips, so `core/sharp/` repeats libvips' order of steps, constants and rounding. No
libvips code is included or linked, but whoever wrote this part had read its source, and in places followed it
closely. Whether that makes `core/sharp/` a derived work under the LGPL is a legal question that nobody has
answered yet. Until someone does, don't assume that the MIT licence at the top of this repository settles it for
that folder or for the Node package. `core/sharp/svg/` stands apart: it was written from the SVG and CSS specifications
and by comparing pictures with the real sharp, and nobody opened librsvg's source for it. The Python package never calls it, although the engine library contains it.
