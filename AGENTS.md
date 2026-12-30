# Working on turboimg

One image engine in [Blood](https://github.com/anomalyco/blood), with two front ends: a drop-in Pillow
(`bindings/python/turboimg`) and a drop-in sharp (`bindings/node`). Two goals, in this order:

1. **Same results.** Output matches Pillow 13.0.0 byte for byte (files from our own deflate and WebP compressors excepted), and the upstream tests pass.
2. **As fast as this machine allows.** The target is 100x Pillow. Say what you measured, never what you hope.

## Layout

| Path | What |
|---|---|
| `core/ops/*.blood` | Kernels: `namespace turboimg.ops`, plain functions over byte slices |
| `core/codecs/*.blood`, `core/animation/` | Format codecs; changed areas, palettes, GIF writer |
| `core/sharp/` | sharp's pipeline: decode, ops in libvips order, encode. Only in the Node build: `tools/stage.py` leaves it out of the Python engine, so nothing else may use it. LGPL (it follows libvips), the rest is MIT: every file starts with the SPDX line |
| `core/exports/<domain>.blood` | C entry points `ti_*`, one file per domain |
| `bindings/python/turboimg/*.py` | Pillow's own Python layer (MIT-CMU), edited only where it must be |
| `bindings/python/turboimg/_core/<domain>.py` | Replaces `_imaging.c`: ctypes calls into the engine |
| `tests/oracle/` | Our output against the installed Pillow, byte for byte |
| `tests/run_pillow_suite.py` | Pillow's own tests, with `PIL` aliased to `turboimg` |
| `benchmarks/cases/<domain>.py` | One `@case` per operation |
| `benchmarks/chart.py` | Draws `assets/` from the results; rerun it when they change |

Pillow's C is the spec: `~/ti/pillow-src/src` (in WSL). sharp is `~/ti/sharp-src`. Blood's own source, docs and
`pkg/image` (MIT; fast codecs and a Pillow-exact RGBA resampler to depend on or adapt) are in `~/ti/blood-src`; start with
`skills/blood/SKILL.md`, `docs/guide/{perf,concurrency,ffi}.md` and `skills/blood/references/{language,traps,errors}.md`.

## Commands

From Git Bash on Windows, `tools/w` runs `tools/dev.sh` inside WSL on the same checkout:

```sh
tools/w build                       # engine + ctypes table; ~1-3 s
tools/w oracle tests/oracle/test_x.py
tools/w fb-pillow ...               # also fb-oracle, fb-bench: with the development fallback, below
tools/w pillow test_image_resize.py -n 4
tools/w bench benchmarks/bench.py -k resize
tools/w py fuzz/fuzz.py --seconds 30 # damaged files against Pillow; saves what breaks to build/fuzz
powershell -File tools/windows/build.ps1        # the native Windows build
```

`fb-pillow` and `fb-oracle` send core calls nobody has written yet to the real Pillow and list them at the
end. A domain is finished when its tests pass and its functions are gone from that list. Shipped code never falls back.

For anything longer, write a script under `build/` (ignored) and run `tools/w sh build/x.sh`. Git Bash rewrites
`/paths` in arguments, so set `MSYS_NO_PATHCONV=1` when calling `wsl.exe` yourself.

## Pixel layout (same as Pillow's C core)

Rows are contiguous: `stride = width * pixelsize`. `1`/`L`/`P` 1 byte (`1` stores 0 or 255), `I;16*` 2, all others 4:
`I` int32, `F` float32, `RGB` = R,G,B,255, and `LA`/`La`/`PA` = L,L,L,A.

## Exports

- Return `turboimg.OK` (1). A trap returns 0 by itself, errors are negative (`core/status.blood`), and Python calls `check()`.
- Validate every length and dimension against the slice before touching pixels. Bad input returns `BAD_ARG`; it never traps.
- `[u8]` crosses as `(ptr, size_t)`; `mut` slices must not overlap any other. For in-place work take one `mut` slice.
- Wrap work in `provide { std.tasks.PoolTasks } { .. }`. The pool lives between calls: dispatch costs about
  1 µs while it is awake but 100-300 µs after a few idle ms, so keep jobs under about 150 µs on one thread.
- The caller owns every buffer. Return variable-size output through a caller buffer with a safe bound and a length.
- Engine functions hold no global state.

## Making it fast

- Order of attack: skip work, then better algorithm, then SIMD, then threads. Threads alone give 8-16x here.
- SIMD is AVX2 (`std.simd.u8x32`, `i16x16`, `f32x8`). Check with `blood profile ... --asm` that loops vectorize and that no
  bounds or overflow checks remain inside them. `@overflow(wrap)` goes on small inline helpers.
- `par_for_chunks_mut(mut dst, turboimg.par.chunk_bytes(stride, h, cost, width)) { i, mut band => .. }`. Callbacks can read
  captured slices and scalars but can't call a closure they captured. A single chunk runs on the caller.
- Simple per-pixel ops hit memory bandwidth, not CPU: fuse passes, touch each cache line once, avoid temporaries bigger than L2.
- Small images matter: keep the fixed cost per call near the ctypes floor (~1 µs).
- Reuse memory: `im.like()` takes pooled buffers. Never `memset` something you overwrite.

## Blood traps we hit

- `priv` names still collide across `turboimg.ops`, so prefix helpers with their subject.
- A shift count must have the operand's type. Reinterpret SIMD lanes through an array: store, then reload.
- Float `to_i32()`/`to_u8()` breaks vectorization; add a magic number and use `to_bits`. `.trunc()` through `to_array` is fine.
- A `simd<bool>` carried around a loop is slow; carry 0/1 vectors. `swizzle` works within each 16-byte half.
- Fixed-size arrays with masked offsets need no bounds checks. `mut px[a..b]` is legal only as an argument.
- `par_for_chunks_mut` gives one output slice: put planes in one buffer. `provide PoolTasks` belongs in `@export` functions only.
- Memory-bound kernels peak at 4-8 threads: wrap them in `turboimg.par.LightTasks`.
- Cut the rows of a window into equal-length slices held in plain locals, and one bounds check covers them all.
- Matching on a constant inside an inlined generic multiplies compile time. Unreferenced functions aren't type-checked.
- A plain u16 high-multiply loop becomes `vpmulhuw`. Saturating f64 to i32 doesn't vectorize: add 1.5*2^52 instead.
- Loads exactly 4096 bytes from recent stores stall. GNU `as` splits macro arguments at spaces: write `4*\D`.
- Blood's `sin`/`cos`/`pow` differ from libm in the last bit; where Pillow uses them, match libm.
- The number of threads must never shape output bytes: cut work by the input alone.
- Huge pages (`madvise`) for big buffers were tried: first use got slower, later use no faster.
- Waking the pool costs 40 us or more and one core copies about 25 GB/s, so a copy under 3 MB stays on one thread.

## The planner

`_core/plan.py` lets an image wait as one colour, or as a table look-up over another image; `view.py` does the same for crops, flips and
quarter turns, `plancolor.py` for conversions, matrices and bands of large images. `point`, `invert`, `blend` and the
chops merge such plans instead of running them, and reading `im.buf` does the work. `TURBOIMG_PLAN=0` turns it off; test both ways.

## The connector

`bindings/python/src/` is C on Python's stable ABI: `connector.c` (calls into the engine for 40 ns instead of ctypes' 280,
pixel access, shapes), `pixels.h` (lists of pixels), `images.h` (`Buffer` and `Core`, the base of `ImagingCore`), `small.h` (`fill`, `crop`, `paste` under
64 KB), `read.h` (`split`, `merge`, `getbbox` and others, which call the engine directly for small images), `arrow.h`. It is optional: `_core/pyimages.py` has the same two classes in Python, so change both. A C method takes the plain case
and hands the rest, errors included, to the Python method of the same name with `py_` in front (`by_connector`).
Test both ways: `TURBOIMG_CONNECTOR=0`. Reading ints and tuples without a call relies on their layout, learnt and checked at
start-up (`learn_ints`); keep the fallback. `PyArg_ParseTuple` must not use `#`. Keep a name on any temporary whose address you pass.

## Windows

Build with `tools/windows/build.ps1` (`build_node.ps1` for the Node package), then run `python -m pytest tests/oracle` with `PYTHONPATH=bindings/python`. The few places
where Pillow itself differs there are listed with reasons in `tests/oracle/conftest.py`; turboimg gives the Linux result everywhere.

## House rules

- Files stay under ~600 lines with one subject each. Doc comments say why, in plain words.
- Own only your domain's files. Change a shared file (`image.py`, `native.py`, `par.blood`, `dev.sh`) only for a small, general fix, and say so.
- Don't edit an upstream test. If one can't pass, name it and the reason.
- At most 4 pytest workers. `bench` holds a machine-wide lock; other agents share this CPU, so re-measure anything surprising.
- Never report a number you didn't measure, and never special-case a benchmark.
