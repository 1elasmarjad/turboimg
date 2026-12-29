# Changes

## 0.1.0

The first release.

- **Python:** Pillow 13.0.0's API on a new engine. Pixels and most saved files are the same byte for byte. On average 7.9 times
  faster than Pillow over 439 operations (geometric mean, Core i7-13700K).
- **Node.js:** sharp 0.35.6's API on the same engine. On average 6.0 times faster than sharp over 23 jobs run one at a time.
- **Runs on** 64-bit Linux (glibc 2.34 or newer) and Windows, with a CPU that has AVX2.
- **Missing:** AVIF and HEIF in the Node package. In Python, fonts, colour management and AVIF need Pillow 13 installed.

The README lists the known differences and every benchmark.
