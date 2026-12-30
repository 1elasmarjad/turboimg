# turboimg: a faster Pillow for Python

Pillow's API on a multithreaded SIMD image engine: open, resize, crop, filter, convert and save JPEG, PNG, WebP, GIF, TIFF
and Pillow's other formats. Replace `from PIL import Image` with `from turboimg import Image`.

```python
from turboimg import Image

im = Image.open("photo.jpg")
im.thumbnail((800, 800))
im.save("small.webp")
```

Over 439 operations it is 8.0 times faster than Pillow 13.0.0 on average (geometric mean, Core i7-13700K). Pixels and most saved
files are compared with Pillow's byte for byte. It needs Python 3.11 or newer on 64-bit Linux or Windows, and a CPU with
AVX2. Fonts, colour management and AVIF also need Pillow 13 installed.

[Benchmarks and known differences](https://github.com/1elasmarjad/turboimg#benchmarks)
