# turboimg for Node.js

sharp's API on the turboimg engine. sharp's own JavaScript is kept, so its [documentation](https://sharp.pixelplumbing.com)
applies as it is; only the native addon is different. It follows sharp 0.35.6 with libvips 8.18.8.

```js
const sharp = require("turboimg");
await sharp("photo.jpg").resize(800).webp().toFile("small.webp");
```

Build it with `tools/dev.sh node-build` on Linux or `tools\windows\build_node.ps1` on Windows.

## Formats

| | Reads | Writes |
|---|---|---|
| JPEG, PNG, WebP, GIF, TIFF, raw pixels, `.v` | yes | yes |
| Deep Zoom, Zoomify, Google, IIIF (`tile()`) | | yes |
| SVG, SVGZ | yes | |
| AVIF, HEIF, PDF, JPEG 2000, JPEG XL, `text` input | no | no |

A format that is missing fails with sharp's usual error, such as "Input file contains unsupported image format".

SVG covers shapes, strokes and dashes, gradients, patterns, clip paths, masks, markers, `use`, `switch`, style sheets, nested
images, and text with the fonts of the system (TrueType and OpenType, kerning, Arabic joining, text from right to left).
`density`, `stylesheet` and the size limits work as in sharp. Not covered: `feImage` and the lighting filters, which let the
picture through unchanged, vertical text, the reordering Indic scripts need, colour emoji and `highBitdepth`.
Variable fonts are used at their default weight. A drawing never loads files or addresses, and one that would take
unreasonable work or memory fails with "SVG is too complex to render".

## Results

Pixels are those of sharp, most of them exactly. JPEG files are the same byte for byte, with the
`mozjpeg` options too. A result never depends on the number of threads or on the system, apart from the fonts it has.
`tests/sharp_oracle.mjs`, `sharp_jpegs.mjs`, `sharp_tiles.mjs`, `sharp_gains.mjs` and `sharp_svgs.mjs` compare the two, `sharp_lossy.mjs` the quality
and size of files that lose something, and `sharp_tiny.mjs` every job on pictures of a few pixels;
`fuzz/fuzz_svg.mjs` feeds it damaged and hostile drawings. What differs:

- **Off by one.** `normalise`, `modulate`, CLAHE and 16-bit pipelines round some samples the other way, at most a few in a thousand.
- **PNG, WebP, GIF and TIFF files** hold the same pixels where the format is lossless, but other bytes. Lossy
  WebP and palettes hold slightly other pixels too, equally close to the original: over 24 photographs WebP files came to
  99-101%, palette PNG files to 96-99% and GIF files to 97% of sharp's size, with quality within 0.2 dB on average
  (`tests/sharp_lossy.mjs`). Drawings vary more: a single file can be a fifth larger, or lose 2 dB more at a low `quality`.
- **CMYK without a profile**, taken through `pipelineColourspace` of `lab`, `xyz` or `scrgb`, is converted; sharp hands on the ink
  values as if they were light.
- **`resize` with `kernel: "nearest"`** followed by a filter can differ in one column, where a sample lies between two pixels.
- **Gain maps** are applied before a turn or crop that comes ahead of the resize. Apple's variant is read as a plain picture.
- **Deep Zoom**: `vips-properties.xml` leaves out the date and fields about the loader. A ZIP over 4 GB is refused.

## Options that do less than in sharp

| Option | Here |
|---|---|
| `webp({ minSize })` | No effect: animations never have key frames that could be saved |
| `sharp.cache()` | Results are never kept. `memory` limits the buffers that finished jobs leave for the next ones, 50 MB unless set |
| `sharp.simd()` | Only reads back. The engine picks the loops that suit the processor |

`sharp.concurrency()` limits the threads of one job, as in sharp. Jobs that run at the same time share the processor.

## Speed

Milliseconds for one job after another, and how many times as many jobs a second with eight in flight. Best of three rounds
against sharp 0.35.6 on an i7-13700K (`tools/dev.sh node-bench --rounds 3`), other work running on the machine.

| Job | sharp | turboimg | | Eight at once |
|---|---|---|---|---|
| JPEG to JPEG, 2725 to 720 wide | 14.0 | 1.8 | 7.7x | 3.7x |
| The same with `mozjpeg` | 35.9 | 4.7 | 7.7x | 4.4x |
| Small JPEG to JPEG, 600 to 200 wide | 3.0 | 0.53 | 5.6x | 8.2x |
| JPEG to JPEG, full size | 30.4 | 3.6 | 8.5x | 3.8x |
| JPEG to WebP, 720 wide | 39.8 | 7.7 | 5.2x | 3.2x |
| JPEG to PNG, 720 wide | 18.7 | 3.9 | 4.9x | 2.1x |
| PNG to PNG, 2048 to 720 wide | 26.0 | 7.9 | 3.3x | 1.9x |
| PNG to WebP, 2048 to 720 wide | 81.3 | 27.0 | 3.0x | 1.7x |
| WebP to JPEG, 1024 to 320 wide | 10.7 | 7.2 | 1.5x | 1.5x |
| Blur, JPEG out | 34.1 | 6.0 | 5.7x | 2.8x |
| Sharpen, JPEG out | 45.9 | 5.3 | 8.6x | 4.2x |
| Composite, JPEG out | 70.7 | 8.0 | 8.8x | 4.6x |
| SVG text over a JPEG, 720 wide | 25.4 | 3.3 | 7.7x | 4.7x |
| SVG to PNG | 2.4 | 1.2 | 2.1x | 2.0x |

WebP input gains least: more than half of that job is reading coefficients, each of which depends on the one before.
