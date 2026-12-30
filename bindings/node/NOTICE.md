# Where this package comes from

The JavaScript layer in `lib/` is sharp 0.35.6 by Lovell Fuller and others, under the Apache License
2.0 (see `LICENSE`). The API, argument checks and documentation are theirs.

What we changed:

- `lib/sharp.mjs` is new. It replaces the loader for sharp's C++ addon with the turboimg engine.
- `lib/blob.mjs` is new. It packs a job's options for the engine.
- `lib/utility.mjs` reports the versions of this package instead of those of libvips' libraries.
- `scripts/build.mjs` is sharp's script that makes `dist/` from `lib/`.

`lib/profiles/cmyk.icm` is by Graeme W. Gill, who released it into the public domain. It is the profile
libvips assumes for CMYK pictures without one.

The colour conversions follow the arithmetic of Little CMS by Marti Maria (MIT licence), so that the
numbers come out the same.

UltraHDR files follow the arithmetic and layout of Google's libultrahdr (Apache 2.0 or MIT licence), for
the same reason.

The engine and `src/addon.c` are turboimg's own. No code from sharp's C++ addon is included. The part of the engine that
repeats sharp's pipeline (`core/sharp` in the source) follows libvips closely and is under libvips' licence, the LGPL 2.1 or later
(`licenses/libvips.txt`); the rest is under the MIT licence (`licenses/turboimg.txt`). The full source of both, and how to
build it, is at https://github.com/1elasmarjad/turboimg, with a tag for every release. `licenses/THIRD_PARTY.md` says more, and
`licenses/` has the licences of everyone whose work the engine follows.
